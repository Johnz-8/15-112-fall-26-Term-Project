"""Ecosystem Life: Conway's Game of Life, grown into a food chain.

Four species share a 40 x 40 board, stored as a 2D list of creature
objects (None means empty), over a parallel 2D list of zones:
    Plant      - spreads into open neighbors, faster on fertile ground
    Herbivore  - eats a neighboring plant each turn; herds follow a
                 Conway-style rule (see World.updateHerds)
    Predator   - pounces on a herbivore within 2 cells, moving onto its
                 cell and sometimes leaving a child behind
    Scavenger  - pounces on a corpse within 2 cells the same way
    Corpse     - left when a herbivore or predator starves or grows old
Fertile ground doubles plant growth and toxic ground blocks all births.
Seasons, when a level turns them on, scale plant growth.

Each generation: predators, scavengers, herbivores and plants act (in a
random order within each species), herds follow their Conway-style rule,
then everything ages.

The game has three levels, each with a different kind of goal and a
placement budget, plus a sandbox with no goal or budget.

Controls (game screen):
    Left click / drag  - paint with the selected brush
    Right drag         - fill a rectangle with the selected brush
    Space              - play or pause
    S                  - advance one generation
    Up / Down          - speed up / slow down
    Z                  - select the next brush
    R                  - restart the level
    Escape             - back to the title screen
Grading shortcuts (any screen):
    1 / 2 / 3 / 0      - jump to level 1, 2, 3 or the sandbox
    H                  - help screen
    F                  - fast-forward 50 generations (game screen)
    W / L              - force a win / loss (game screen, levels only)
"""

from cmu_graphics import *

# Imported after cmu_graphics, whose star import exports its own `random`.
import random


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

ROWS, COLS = 40, 40
EMPTY = 'Empty'  # What World.nameAt returns for a cell with no creature.

# Zones, stored in a 2D list parallel to the cells.
NORMAL, FERTILE, TOXIC = 'Normal', 'Fertile', 'Toxic'
ZONES = (NORMAL, FERTILE, TOXIC)
ZONE_GROWTH = {NORMAL: 1.0, FERTILE: 2.0, TOXIC: 0.0}

# Seasons as (name, plant growth multiplier).
SEASONS = (('Spring', 1.3), ('Summer', 1.0), ('Autumn', 0.6),
           ('Winter', 0.2))
NO_SEASONS = ('No seasons', 1.0)
SEASON_LENGTH = 25  # Generations per season.

# Brushes, in the order the panel shows them.
BRUSHES = ('Plant', 'Herbivore', 'Predator', 'Scavenger', FERTILE, TOXIC,
           'Eraser')

# Colors shared by every screen, so the visual design stays consistent.
PALETTE = {
    'background': rgb(236, 240, 232),
    'panel': rgb(250, 250, 246),
    'border': rgb(196, 204, 192),
    'grid': rgb(232, 234, 226),
    'text': rgb(40, 50, 45),
    'muted': rgb(112, 122, 116),
    'accent': rgb(46, 112, 84),
    'button': rgb(228, 233, 224),
    'hover': rgb(208, 222, 208),
    'lost': rgb(176, 58, 58),
}
ZONE_COLORS = {NORMAL: rgb(252, 251, 246), FERTILE: rgb(207, 232, 190),
               TOXIC: rgb(224, 204, 232)}
FERTILE_PLANT_COLOR = rgb(20, 175, 50)  # A richer green on fertile ground.
# Outlines creatures on toxic ground, so they keep their own colors.
TOXIC_OUTLINE = rgb(120, 0, 170)

# Layout, in pixels.
WINDOW_WIDTH, WINDOW_HEIGHT = 920, 640
MARGIN = 20
PANEL_WIDTH = 260
GAP = 8
BUTTON_HEIGHT = 28
ROW_SPACING = BUTTON_HEIGHT + 6
PANEL_Y = {'goal': 48, 'progress': 100, 'season': 164, 'population': 192,
           'brushes': 352}  # The controls go right below the brushes.

# Timing and the dashboard.
FRAMES_PER_SECOND = 30
# Generations per second. A frame on a busy board takes
# about 30 ms (redraw 10, step 5, the rest is cmu_graphics).
SPEEDS = (0.5, 1, 2, 5, 10, 20, 30)
MESSAGE_FRAMES = 45            # How long a warning stays on screen.
FAST_FORWARD = 50              # Generations skipped by the F shortcut.
GRAPH_LENGTH = 100             # Generations shown in each sparkline.


# ---------------------------------------------------------------------------
# Species
# ---------------------------------------------------------------------------

class Creature:
    """Something that lives in one cell and dies of old age.

    Each species is a subclass that overrides these class attributes and,
    where it behaves differently, these methods.
    """
    name = 'Creature'
    color = 'black'
    lifespan = 100
    bornOn = {EMPTY}  # What a cell must hold for this species to be born.
    food = set()      # Names of the species it eats.
    summary = ''

    def __init__(self):
        self.age = 0

    def act(self, world, row, col):
        """Take this creature's turn. Plain creatures do nothing."""
        pass

    def growOlder(self):
        self.age += 1

    def isDead(self):
        return self.age >= self.lifespan

    def remains(self):
        """Return what is left in the cell after death: nothing."""
        return None

    def describe(self):
        return f'{self.name}   age {self.age}'


class Plant(Creature):
    name = 'Plant'
    color = rgb(70, 150, 80)
    spreadChance = 0.1  # Per open neighbor, before season and zone.
    summary = ('Spreads into empty neighbors: twice as fast on fertile '
               'ground, slower in autumn and winter. Never dies of age.')

    def isDead(self):
        """Plants don't age out; only grazing, trampling and painting
        remove them."""
        return False

    def act(self, world, row, col):
        """Sprout a new plant in each open neighbor, by chance."""
        for spotRow, spotCol in world.openSpots(row, col, self):
            chance = self.spreadChance * world.growthAt(spotRow, spotCol)
            if random.random() < chance:
                world.cells[spotRow][spotCol] = Plant()


class Corpse(Creature):
    """Food for scavengers. Its lifespan is how long it takes to rot."""
    name = 'Corpse'
    color = rgb(176, 146, 124)
    lifespan = 15
    summary = ('Left when a herbivore or predator starves or grows old. '
               f'Rots away after {lifespan} generations.')


class Animal(Creature):
    """A creature that must eat to keep its energy up.

    Each turn it eats one random food within eatRadius, which refills its
    energy, or loses one energy. It starves at zero and leaves its remains:
    a corpse, except for scavengers.
    """
    eatRadius = 1
    maxEnergy = 5
    bornOn = {EMPTY, 'Plant'}  # Newborn animals trample plants.

    def __init__(self):
        super().__init__()
        self.energy = self.maxEnergy

    def act(self, world, row, col):
        self.tryToEat(world, row, col)
        if self.isDead():
            world.cells[row][col] = self.remains()

    def tryToEat(self, world, row, col):
        """Eat one random food in range; return its (row, col), or None if
        there was nothing to eat."""
        meals = world.findNear(row, col, self.eatRadius, self.food)
        if meals == []:
            self.energy -= 1
            return None
        mealRow, mealCol = random.choice(meals)
        world.cells[mealRow][mealCol] = None
        self.energy = self.maxEnergy
        return (mealRow, mealCol)

    def isDead(self):
        return super().isDead() or self.energy <= 0

    def remains(self):
        return Corpse()

    def describe(self):
        return (super().describe() +
                f'   energy {self.energy}/{self.maxEnergy}')


class Herbivore(Animal):
    """Grazes on plants. Herds follow a Conway-style rule, which
    World.updateHerds applies to the whole board at once."""
    name = 'Herbivore'
    color = rgb(226, 156, 44)
    lifespan = 60
    maxEnergy = 4
    food = {'Plant'}
    # Herd rules, as herbivore-neighbor counts. These are the "Maze" rule
    # (B3/S12345), a Conway variant whose herds hold together better.
    surviveCounts = {1, 2, 3, 4, 5}
    birthCounts = {3}
    summary = ('Eats a neighboring plant each turn. Lives with 1 to 5 '
               'herbivore neighbors; a cell with exactly 3 gives birth '
               'if a plant is next to it.')


class Hunter(Animal):
    """An animal that pounces: when it eats, it moves onto its meal's cell.

    Hunters act one at a time, so two can never claim the same cell. A
    hunter that eats may also leave a child in the cell it left (with
    chance breedChance), unless that cell is toxic or more than crowdLimit
    of its kind already surround it.
    """
    crowdLimit = 3
    breedChance = 1.0  # Chance of a child after a meal; each hunter sets it.

    def act(self, world, row, col):
        meal = self.tryToEat(world, row, col)
        if self.isDead():
            world.cells[row][col] = self.remains()
        elif meal is not None:
            mealRow, mealCol = meal
            world.cells[mealRow][mealCol] = self
            world.cells[row][col] = None
            if (random.random() < self.breedChance and
                    world.canBeBorn(row, col, self) and
                    not self.isCrowded(world, row, col)):
                # type(self) is Predator or Scavenger, so the child matches.
                world.cells[row][col] = type(self)()

    def isCrowded(self, world, row, col):
        return len(world.findNear(row, col, 1, {self.name})) > self.crowdLimit


class Predator(Hunter):
    name = 'Predator'
    color = rgb(196, 52, 60)
    lifespan = 40
    maxEnergy = 6
    food = {'Herbivore'}
    eatRadius = 2
    breedChance = 0.5
    summary = ('Pounces on one herbivore within 2 cells, and may leave a '
               'child behind. Starves without prey and dies of old age.')


class Scavenger(Hunter):
    name = 'Scavenger'
    color = rgb(86, 78, 160)
    lifespan = 50
    # A long fuse lets scavengers wait for the next corpse, and slower
    # breeding avoids a boom that eats every corpse and then starves.
    maxEnergy = 12
    breedChance = 0.5
    food = {'Corpse'}
    eatRadius = 2
    summary = ('Moves onto a corpse within 2 cells to eat it, and may '
               'leave a child behind. Can go 12 turns without food.')

    def remains(self):
        """Leave no corpse, so scavengers can't live off each other."""
        return None


SPECIES = (Plant, Herbivore, Predator, Scavenger, Corpse)
LIVING = ('Plant', 'Herbivore', 'Predator', 'Scavenger')
ACTING_ORDER = ('Predator', 'Scavenger', 'Herbivore', 'Plant')


def speciesNamed(name):
    """Return the species class with this name, or None."""
    for species in SPECIES:
        if species.name == name:
            return species
    return None


# ---------------------------------------------------------------------------
# World: the board and one generation step
# ---------------------------------------------------------------------------

def make2dList(rows, cols, value):
    grid = []
    for row in range(rows):
        grid.append([value] * cols)
    return grid


class World:
    """The board: a 2D list of creatures (None = empty) over a 2D list of
    zones, plus the generation count and each species' population history
    (history[name][i] is the count after generation i + 1)."""

    def __init__(self, rows, cols, seasonsOn):
        self.rows, self.cols = rows, cols
        self.cells = make2dList(rows, cols, None)
        self.zones = make2dList(rows, cols, NORMAL)
        self.seasonsOn = seasonsOn
        self.generation = 0
        self.history = {}
        for species in SPECIES:
            self.history[species.name] = []

    def nameAt(self, row, col):
        creature = self.cells[row][col]
        if creature is None:
            return EMPTY
        return creature.name

    def canBeBorn(self, row, col, species):
        """Return True if species (a class or a creature) can be born in
        this cell: the ground isn't toxic and the cell holds something in
        species.bornOn."""
        return (self.zones[row][col] != TOXIC and
                self.nameAt(row, col) in species.bornOn)

    def findNear(self, row, col, radius, names):
        """Return the (row, col) positions within radius of a cell, not
        counting the cell itself, whose nameAt is in names. The square
        window is clamped to the board."""
        found = []
        for nearRow in range(max(row - radius, 0),
                             min(row + radius + 1, self.rows)):
            for nearCol in range(max(col - radius, 0),
                                 min(col + radius + 1, self.cols)):
                if ((nearRow, nearCol) != (row, col) and
                        self.nameAt(nearRow, nearCol) in names):
                    found.append((nearRow, nearCol))
        return found

    def openSpots(self, row, col, species):
        """Return the neighbors of a cell where species can be born."""
        spots = []
        for spotRow, spotCol in self.findNear(row, col, 1, species.bornOn):
            if self.canBeBorn(spotRow, spotCol, species):
                spots.append((spotRow, spotCol))
        return spots

    def season(self):
        """Return the current (name, plant growth) season."""
        if not self.seasonsOn:
            return NO_SEASONS
        return SEASONS[(self.generation // SEASON_LENGTH) % len(SEASONS)]

    def growthAt(self, row, col):
        """Return the plant growth multiplier for one cell."""
        return self.season()[1] * ZONE_GROWTH[self.zones[row][col]]

    def positionsOf(self, name):
        """Return every position holding the named species, shuffled so
        no corner of the board always acts first."""
        positions = []
        for row in range(self.rows):
            for col in range(self.cols):
                if self.nameAt(row, col) == name:
                    positions.append((row, col))
        random.shuffle(positions)
        return positions

    def countAll(self):
        """Return a dict from species name to its count on the board."""
        counts = {}
        for species in SPECIES:
            counts[species.name] = 0
        for row in self.cells:
            for creature in row:
                if creature is not None:
                    counts[creature.name] += 1
        return counts

    def step(self):
        """Advance one generation."""
        for name in ACTING_ORDER:
            for row, col in self.positionsOf(name):
                self.cells[row][col].act(self, row, col)
        self.updateHerds()
        self.ageAll()
        self.generation += 1
        counts = self.countAll()
        for name in counts:
            self.history[name].append(counts[name])

    def updateHerds(self):
        """Apply the herbivores' Conway-style rules to every cell at once.

        Every decision is made on the current board before any is
        applied, so the order of cells doesn't matter. Herd deaths leave
        no corpse, which keeps Conway patterns such as blinkers intact.
        """
        deaths, births = [], []
        for row in range(self.rows):
            for col in range(self.cols):
                herd = len(self.findNear(row, col, 1, {'Herbivore'}))
                if self.nameAt(row, col) == 'Herbivore':
                    if herd not in Herbivore.surviveCounts:
                        deaths.append((row, col))
                elif (herd in Herbivore.birthCounts and
                        self.canBeBorn(row, col, Herbivore) and
                        self.findNear(row, col, 1, {'Plant'}) != []):
                    births.append((row, col))
        for row, col in deaths:
            self.cells[row][col] = None
        for row, col in births:
            self.cells[row][col] = Herbivore()

    def ageAll(self):
        """Age every creature, replacing the dead with their remains."""
        for row in range(self.rows):
            for col in range(self.cols):
                creature = self.cells[row][col]
                if creature is not None:
                    creature.growOlder()
                    if creature.isDead():
                        self.cells[row][col] = creature.remains()


def applyBrush(world, row, col, brush):
    """Paint one cell with a brush; return True if the cell changed.

    Zone brushes change the ground, the eraser clears the cell and its
    ground, and species brushes place a new creature.
    """
    if brush in ZONES:
        if world.zones[row][col] == brush:
            return False
        world.zones[row][col] = brush
    elif brush == 'Eraser':
        if world.cells[row][col] is None and world.zones[row][col] == NORMAL:
            return False
        world.cells[row][col] = None
        world.zones[row][col] = NORMAL
    else:
        if world.nameAt(row, col) == brush:
            return False
        world.cells[row][col] = speciesNamed(brush)()
    return True


# ---------------------------------------------------------------------------
# Goals: how a level is won or lost
# ---------------------------------------------------------------------------

class Goal:
    """A level's win condition, with a deadline generation and the species
    it can't be reached without.

    check() and lossReason() are shared by every goal. A goal is lost when
    the deadline arrives, or as soon as a needed species is extinct with
    none of it left in the budget, since nothing can bring it back.
    Subclasses override isWon, progress, status and describe; some also
    extend lossReason, and FreePlayGoal replaces check and clock.
    """
    hasTarget = True  # False for free play, which has nothing to reach.

    def __init__(self, deadline, needed):
        self.deadline = deadline
        self.needed = needed  # Names of the species the goal needs alive.

    def check(self, world, budgetLeft):
        """Return 'won', 'lost', or None while the level continues."""
        if self.isWon(world):
            return 'won'
        elif self.lossReason(world, budgetLeft) is not None:
            return 'lost'
        return None

    def isWon(self, world):
        return False

    def lossReason(self, world, budgetLeft):
        """Return why the goal can no longer be reached, or None if it
        still can. budgetLeft maps brushes to placements left."""
        counts = world.countAll()
        for name in self.needed:
            if counts[name] == 0 and budgetLeft.get(name, 0) == 0:
                return f'Every {name} is gone, and none are left to place.'
        if world.generation >= self.deadline:
            return 'Time ran out.'
        return None

    def clock(self, world):
        return f'Gen {world.generation} / {self.deadline}'

    def progress(self, world):
        """Return how close the goal is, from 0 to 1."""
        return 0

    def status(self, world):
        return ''

    def describe(self):
        return ''


class ReachGoal(Goal):
    """Win by having at least target of one species at the same time."""

    def __init__(self, species, target, deadline):
        super().__init__(deadline, [species])
        self.species = species
        self.target = target

    def count(self, world):
        return world.countAll()[self.species]

    def isWon(self, world):
        return self.count(world) >= self.target

    def progress(self, world):
        return min(self.count(world) / self.target, 1)

    def status(self, world):
        return f'{self.species}s: {self.count(world)} / {self.target}'

    def describe(self):
        return (f'Grow to {self.target} {self.species}s at once by '
                f'generation {self.deadline}.')


class StreakGoal(Goal):
    """Win by holding a condition for length generations in a row.

    Subclasses define the condition in isHeld. The streak is read from
    the population history, so there is no streak state to reset. The
    goal is also lost early once the streak can't finish in time.
    """

    def __init__(self, length, deadline, needed):
        super().__init__(deadline, needed)
        self.length = length

    def isHeld(self, history, index):
        """Return True if the condition held in history entry index."""
        return False

    def streak(self, world):
        """Return how many of the latest generations in a row held."""
        streak = 0
        index = len(world.history['Plant']) - 1
        while index >= 0 and self.isHeld(world.history, index):
            streak += 1
            index -= 1
        return streak

    def isWon(self, world):
        return self.streak(world) >= self.length

    def lossReason(self, world, budgetLeft):
        reason = super().lossReason(world, budgetLeft)
        generationsLeft = self.deadline - world.generation
        if (reason is None and
                self.length - self.streak(world) > generationsLeft):
            reason = (f'Too little time left to hold it for '
                      f'{self.length} generations.')
        return reason

    def progress(self, world):
        return min(self.streak(world) / self.length, 1)


class ReduceGoal(StreakGoal):
    """Win by holding a pest below a count for length generations in a
    row. Lost as soon as a protected species falls below its floor, so
    letting the pest strip the board bare and starve doesn't win."""

    def __init__(self, pest, below, protected, floor, length, deadline):
        super().__init__(length, deadline, [])
        self.pest, self.below = pest, below
        self.protected, self.floor = protected, floor

    def isHeld(self, history, index):
        return history[self.pest][index] < self.below

    def lossReason(self, world, budgetLeft):
        if world.countAll()[self.protected] < self.floor:
            return f'{self.protected}s fell below {self.floor}.'
        return super().lossReason(world, budgetLeft)

    def status(self, world):
        counts = world.countAll()
        return (f'{self.pest}s {counts[self.pest]}   {self.protected}s '
                f'{counts[self.protected]}   held {self.streak(world)}/'
                f'{self.length}')

    def describe(self):
        return (f'Hold {self.pest}s below {self.below} for {self.length} '
                f'generations in a row, by generation {self.deadline}. '
                f'Lose if {self.protected}s drop below {self.floor}.')


class BalanceGoal(StreakGoal):
    """Win by keeping every living species at or above minimum for length
    generations in a row."""

    def __init__(self, minimum, length, deadline):
        super().__init__(length, deadline, LIVING)
        self.minimum = minimum

    def isHeld(self, history, index):
        for name in LIVING:
            if history[name][index] < self.minimum:
                return False
        return True

    def status(self, world):
        """Name the scarcest species, since it is the one to watch."""
        counts = world.countAll()
        scarcest = LIVING[0]
        for name in LIVING:
            if counts[name] < counts[scarcest]:
                scarcest = name
        return (f'Fewest: {scarcest}s {counts[scarcest]}   held '
                f'{self.streak(world)}/{self.length}')

    def describe(self):
        return (f'Keep all four species at {self.minimum}+ for '
                f'{self.length} generations in a row, by generation '
                f'{self.deadline}.')


class FreePlayGoal(Goal):
    """The sandbox goal: nothing to reach, and it never ends."""
    hasTarget = False

    def __init__(self):
        super().__init__(None, [])

    def check(self, world, budgetLeft):
        return None

    def clock(self, world):
        return f'Generation {world.generation}'

    def describe(self):
        return 'No goal and no budget. Build any ecosystem you like.'


# ---------------------------------------------------------------------------
# Levels
# ---------------------------------------------------------------------------

class Level:
    """A hand-built challenge: a starting layout, a placement budget and a
    goal. The layout is a list of (brush, top, left, bottom, right)
    rectangles with inclusive corners. start() builds a fresh world, so
    restarting a level just calls it again."""

    def __init__(self, number, name, story, goal, budget, layout,
                 seasonsOn):
        self.number = number
        self.name = name
        self.story = story
        self.goal = goal
        self.budget = budget  # Dict from brush to placements allowed.
        self.layout = layout
        self.seasonsOn = seasonsOn
        self.world = None
        self.budgetLeft = {}
        self.placements = 0

    def start(self):
        self.world = World(ROWS, COLS, self.seasonsOn)
        for brush, top, left, bottom, right in self.layout:
            for row in range(top, bottom + 1):
                for col in range(left, right + 1):
                    applyBrush(self.world, row, col, brush)
        self.budgetLeft = dict(self.budget)
        self.placements = 0

    def title(self):
        return f'Level {self.number}: {self.name}'

    def brushes(self):
        """Return the brushes this level offers, in panel order."""
        result = []
        for brush in BRUSHES:
            if brush in self.budget:
                result.append(brush)
        return result

    def canAfford(self, brush):
        return self.budgetLeft[brush] > 0

    def canPaintOver(self, row, col, brush):
        """Levels place a creature only on an empty cell (animals may also
        go on plants), so the player can't erase animals. Zone brushes
        work on any cell."""
        if brush in ZONES:
            return True
        return self.world.nameAt(row, col) in speciesNamed(brush).bornOn

    def spend(self, brush):
        self.budgetLeft[brush] -= 1

    def budgetText(self, brush):
        return str(self.budgetLeft[brush])

    def budgetSummary(self):
        parts = []
        for brush in self.brushes():
            parts.append(f'{self.budget[brush]} {brush}')
        return ', '.join(parts)

    def paint(self, row, col, brush):
        """Paint one cell if allowed and affordable; return False only
        when the brush's budget has run out."""
        if not self.canAfford(brush):
            return False
        if (self.canPaintOver(row, col, brush) and
                applyBrush(self.world, row, col, brush)):
            self.spend(brush)
            self.placements += 1
        return True


class SandboxLevel(Level):
    """Free play: every brush, no budget, painting over anything."""

    def __init__(self):
        super().__init__(0, 'Sandbox', 'Experiment freely.', FreePlayGoal(),
                         {}, (), True)

    def title(self):
        return 'Sandbox'

    def brushes(self):
        return BRUSHES

    def canAfford(self, brush):
        return True

    def canPaintOver(self, row, col, brush):
        return True

    def spend(self, brush):
        pass

    def budgetText(self, brush):
        return ''


LEVEL_COUNT = 3


def makeLevel(number):
    """Return a new, unstarted level: 1 to 3, or 0 for the sandbox."""
    if number == 1:
        return Level(
            1, 'Bloom', 'A fertile meadow is waiting for its first herd.',
            ReachGoal('Herbivore', 150, 120),
            {'Plant': 20, 'Herbivore': 10},
            ((FERTILE, 8, 8, 31, 31),
             ('Plant', 12, 8, 13, 31), ('Plant', 20, 8, 21, 31),
             ('Plant', 28, 8, 29, 31)),
            False)
    elif number == 2:
        return Level(
            2, 'Pest Control',
            'Eight herds are stripping the valley bare. Hunt them down '
            'before the meadow is gone.',
            ReduceGoal('Herbivore', 10, 'Plant', 350, 20, 200),
            {'Predator': 6, TOXIC: 20},
            # Eight 3 x 3 herds: more herds than predators, so the player
            # must follow the predators and send more where herds escape.
            (('Plant', 4, 4, 35, 35),
             ('Herbivore', 7, 7, 9, 9), ('Herbivore', 7, 19, 9, 21),
             ('Herbivore', 7, 30, 9, 32), ('Herbivore', 19, 7, 21, 9),
             ('Herbivore', 19, 30, 21, 32), ('Herbivore', 30, 7, 32, 9),
             ('Herbivore', 30, 19, 32, 21), ('Herbivore', 30, 30, 32, 32)),
            False)
    elif number == 3:
        return Level(
            3, 'Equilibrium',
            'The seasons turn. Keep the whole food chain alive through '
            'the winter.',
            BalanceGoal(5, 20, 300),
            {'Plant': 10, 'Herbivore': 8, 'Predator': 6, 'Scavenger': 6},
            ((FERTILE, 14, 14, 25, 25), (TOXIC, 0, 0, 5, 39),
             ('Plant', 12, 8, 27, 31), ('Herbivore', 15, 12, 15, 14),
             ('Herbivore', 19, 25, 19, 27), ('Herbivore', 24, 16, 24, 18)),
            True)
    return SandboxLevel()


# ---------------------------------------------------------------------------
# UI helpers: text, bars and buttons
# ---------------------------------------------------------------------------

def wrapText(text, maxChars):
    """Split text into lines of at most maxChars characters, breaking only
    between words."""
    lines = []
    line = ''
    for word in text.split():
        if line == '':
            line = word
        elif len(line) + 1 + len(word) <= maxChars:
            line += ' ' + word
        else:
            lines.append(line)
            line = word
    if line != '':
        lines.append(line)
    return lines


def drawWrapped(text, left, top, maxChars, size, color):
    """Draw text as left-aligned wrapped lines; return the y below them."""
    for line in wrapText(text, maxChars):
        drawLabel(line, left, top, align='left-top', size=size, fill=color)
        top += size + 5
    return top


def drawLegendRow(color, name, text, left, top, maxChars):
    """Draw an optional color swatch, a bold name and wrapped text beside
    it; return the y below the row."""
    if color is not None:
        drawRect(left, top + 1, 14, 14, fill=color, border=PALETTE['border'])
    drawLabel(name, left + 22, top, align='left-top', size=13, bold=True,
              fill=PALETTE['text'])
    return drawWrapped(text, left + 110, top, maxChars, 12,
                       PALETTE['text']) + 8


def drawBar(left, top, width, height, fraction, color):
    """Draw a progress bar filled to fraction (0 to 1)."""
    drawRect(left, top, width, height, fill=PALETTE['button'])
    fraction = min(max(fraction, 0), 1)
    if fraction > 0:
        drawRect(left, top, width * fraction, height, fill=color)


def drawBackground(app):
    drawRect(0, 0, app.width, app.height, fill=PALETTE['background'])


def brushColor(brush):
    if brush in ZONES:
        return ZONE_COLORS[brush]
    elif brush == 'Eraser':
        return ZONE_COLORS[NORMAL]
    return speciesNamed(brush).color


class Button:
    """A clickable rectangle that runs an action string (see doAction)."""

    def __init__(self, label, action, left, top, width, height):
        self.label = label
        self.action = action
        self.left, self.top = left, top
        self.width, self.height = width, height

    def contains(self, x, y):
        return (self.left <= x <= self.left + self.width and
                self.top <= y <= self.top + self.height)

    def isSelected(self, app):
        return False

    def draw(self, app):
        """Draw the background, highlighted when selected or hovered,
        then the contents, which subclasses override."""
        if self.isSelected(app):
            fill, textColor = PALETTE['accent'], 'white'
        elif self.contains(app.mouseX, app.mouseY):
            fill, textColor = PALETTE['hover'], PALETTE['text']
        else:
            fill, textColor = PALETTE['button'], PALETTE['text']
        drawRect(self.left, self.top, self.width, self.height, fill=fill,
                 border=PALETTE['border'])
        self.drawContents(app, textColor)

    def drawContents(self, app, textColor):
        drawLabel(self.label, self.left + self.width / 2,
                  self.top + self.height / 2, size=13, bold=True,
                  fill=textColor)


class BrushButton(Button):
    """A brush button with a color swatch and the brush's budget left."""

    def __init__(self, brush, left, top, width, height):
        super().__init__(brush, f'brush {brush}', left, top, width, height)
        self.brush = brush

    def isSelected(self, app):
        return app.brush == self.brush

    def drawContents(self, app, textColor):
        centerY = self.top + self.height / 2
        drawRect(self.left + 8, centerY - 7, 14, 14,
                 fill=brushColor(self.brush), border=PALETTE['border'])
        drawLabel(self.label, self.left + 30, centerY, align='left',
                  size=12, bold=True, fill=textColor)
        drawLabel(app.level.budgetText(self.brush),
                  self.left + self.width - 8, centerY, align='right',
                  size=12, fill=textColor)


class LevelCard(Button):
    """A level-select button that shows a level's story, goal and budget."""

    def __init__(self, level, isDone, left, top, width, height):
        super().__init__(level.name, f'level {level.number}', left, top,
                         width, height)
        self.level = level
        self.isDone = isDone

    def drawContents(self, app, textColor):
        left = self.left + 16
        maxChars = 34
        drawLabel(f'LEVEL {self.level.number}', left, self.top + 16,
                  align='left-top', size=12, bold=True,
                  fill=PALETTE['accent'])
        drawLabel(self.level.name, left, self.top + 36, align='left-top',
                  size=22, bold=True, fill=textColor)
        y = drawWrapped(self.level.story, left, self.top + 72, maxChars, 12,
                        PALETTE['muted'])
        for heading, text in (('Goal', self.level.goal.describe()),
                              ('Budget', self.level.budgetSummary())):
            drawLabel(heading, left, y + 12, align='left-top', size=12,
                      bold=True, fill=textColor)
            y = drawWrapped(text, left, y + 30, maxChars, 12, textColor)
        if self.isDone:
            drawLabel('Completed', left, self.top + self.height - 30,
                      align='left-top', size=13, bold=True,
                      fill=PALETTE['accent'])


# ---------------------------------------------------------------------------
# Board layout: converting between cells and pixels
# ---------------------------------------------------------------------------

def boardLayout(app):
    """Return (left, top, cellSize) for a board of square cells that fills
    the space left of the panel."""
    world = app.level.world
    width = app.width - PANEL_WIDTH - 3 * MARGIN
    height = app.height - 2 * MARGIN
    cellSize = max(min(width / world.cols, height / world.rows), 1)
    return (MARGIN, MARGIN, cellSize)


def panelLeft(app):
    return app.width - MARGIN - PANEL_WIDTH


def areaPixels(app, top, bottom, left, right):
    """Return (x, y, width, height) in pixels of the cells in rows top to
    bottom - 1 and columns left to right - 1."""
    boardLeft, boardTop, size = boardLayout(app)
    return (boardLeft + left * size, boardTop + top * size,
            (right - left) * size, (bottom - top) * size)


def getCell(app, x, y):
    """Return the (row, col) under pixel (x, y), or None if off the board."""
    left, top, size = boardLayout(app)
    row = int((y - top) // size)
    col = int((x - left) // size)
    if 0 <= row < app.level.world.rows and 0 <= col < app.level.world.cols:
        return (row, col)
    return None


def getClampedCell(app, x, y):
    """Return the (row, col) nearest pixel (x, y), clamped to the board."""
    left, top, size = boardLayout(app)
    world = app.level.world
    row = int((y - top) // size)
    col = int((x - left) // size)
    return (min(max(row, 0), world.rows - 1),
            min(max(col, 0), world.cols - 1))


def rectArea(start, end):
    """Return (top, bottom, left, right) of the rectangle spanning two
    (row, col) corners, given in any order. bottom and right are
    exclusive, like range()."""
    top, bottom = sorted((start[0], end[0]))
    left, right = sorted((start[1], end[1]))
    return (top, bottom + 1, left, right + 1)


def graphPoint(index, count, maxCount, box):
    """Return the pixel for the index-th of the last GRAPH_LENGTH counts in
    a (left, top, width, height) box, scaled so maxCount reaches the top
    (with 2 px of padding)."""
    left, top, width, height = box
    x = left + index * width / (GRAPH_LENGTH - 1)
    y = top + height - 2 - (height - 4) * count / maxCount
    return (x, y)


# ---------------------------------------------------------------------------
# App state and actions
# ---------------------------------------------------------------------------

# Keys that work on every screen (the grading shortcuts) and on the game
# screen only. Values are action strings for doAction.
SHORTCUT_KEYS = {'1': 'level 1', '2': 'level 2', '3': 'level 3',
                 '0': 'level 0', 'h': 'help'}
GAME_KEYS = {'space': 'play', 's': 'step', 'up': 'faster', 'down': 'slower',
             'z': 'nextBrush', 'r': 'restart', 'escape': 'screen title',
             'f': 'fastForward', 'w': 'win', 'l': 'lose'}


def onAppStart(app):
    app.stepsPerSecond = FRAMES_PER_SECOND
    # Worst case: a rect per cell for the zones, the creatures and the
    # toxic outlines, plus grid lines, the panel and its sparklines. Raise
    # the default 2500 cap.
    app.setMaxShapeCount(3 * ROWS * COLS + 2500)
    app.menuLevels = []  # Unstarted levels, for the level-select cards.
    for number in range(1, LEVEL_COUNT + 1):
        app.menuLevels.append(makeLevel(number))
    app.completed = set()  # Numbers of the levels won this session.
    app.level = None
    app.screen = 'title'
    app.helpReturn = 'title'  # Where the help screen's Back button goes.
    app.mouseX, app.mouseY = -1, -1
    app.brush = BRUSHES[0]
    app.isRunning = False
    app.speedIndex = SPEEDS.index(5)  # Start at 5 generations a second.
    app.stepTimer = 0  # Counts up by the speed (see game_onStep).
    app.rectStart = app.rectEnd = None  # Right-drag rectangle corners.
    app.message = ''
    app.messageTimer = 0
    app.result = None  # 'won' or 'lost' once a level ends.
    app.resultText = ''


def goToScreen(app, screen):
    app.screen = screen
    setActiveScreen(screen)


def startLevel(app, number):
    """Start (or restart) a level with a fresh world, paused."""
    app.level = makeLevel(number)
    app.level.start()
    app.brush = app.level.brushes()[0]
    app.isRunning = False
    app.stepTimer = 0
    app.rectStart = app.rectEnd = None
    app.messageTimer = 0
    app.result = None
    goToScreen(app, 'game')


def showMessage(app, text):
    app.message = text
    app.messageTimer = MESSAGE_FRAMES


def advance(app):
    """Step the world once, and end the level if its goal is decided."""
    level = app.level
    level.world.step()
    result = level.goal.check(level.world, level.budgetLeft)
    if result == 'won':
        endLevel(app, 'won',
                 f'Goal reached in {level.world.generation} generations.')
    elif result == 'lost':
        endLevel(app, 'lost',
                 level.goal.lossReason(level.world, level.budgetLeft))


def fastForward(app):
    """Advance up to FAST_FORWARD generations, stopping if the level ends."""
    count = 0
    while count < FAST_FORWARD and app.screen == 'game':
        advance(app)
        count += 1


def endLevel(app, result, reason):
    app.isRunning = False
    app.result = result
    app.resultText = reason
    if result == 'won':
        app.completed.add(app.level.number)
    goToScreen(app, 'result')


def doAction(app, action):
    """Run an action string from a button or a key, like 'play' or
    'brush Plant'. The first word is the command."""
    words = action.split()
    command = words[0]
    if command == 'screen':
        goToScreen(app, words[1])
    elif command == 'level':
        startLevel(app, int(words[1]))
    elif command == 'help' and app.screen != 'help':
        app.helpReturn = app.screen
        goToScreen(app, 'help')
    elif command == 'back':
        goToScreen(app, app.helpReturn)
    elif command == 'brush':
        app.brush = words[1]
    elif command == 'nextBrush':
        brushes = app.level.brushes()
        app.brush = brushes[(brushes.index(app.brush) + 1) % len(brushes)]
    elif command == 'play':
        app.isRunning = not app.isRunning
    elif command == 'step':
        advance(app)
    elif command == 'faster':
        app.speedIndex = min(app.speedIndex + 1, len(SPEEDS) - 1)
    elif command == 'slower':
        app.speedIndex = max(app.speedIndex - 1, 0)
    elif command == 'restart':
        startLevel(app, app.level.number)
    elif command == 'next':
        startLevel(app, app.level.number + 1)
    elif command == 'fastForward':
        fastForward(app)
    elif command == 'win' and app.level.goal.hasTarget:
        endLevel(app, 'won', 'Won with the W grading shortcut.')
    elif command == 'lose' and app.level.goal.hasTarget:
        endLevel(app, 'lost', 'Lost with the L grading shortcut.')


def pressButtons(app, buttons):
    """Run the action of the button under the mouse, if any; return True
    if a button was pressed."""
    for button in buttons:
        if button.contains(app.mouseX, app.mouseY):
            doAction(app, button.action)
            return True
    return False


def pressShortcut(app, key):
    if key in SHORTCUT_KEYS:
        doAction(app, SHORTCUT_KEYS[key])


def paintAt(app, row, col):
    """Paint one cell with the current brush. Return False, and warn the
    player, if the brush's budget has run out."""
    if app.level.paint(row, col, app.brush):
        return True
    showMessage(app, f'No {app.brush} placements left')
    return False


def fillRect(app, start, end):
    """Paint every cell in the rectangle between two corners, stopping if
    the budget runs out."""
    top, bottom, left, right = rectArea(start, end)
    for row in range(top, bottom):
        for col in range(left, right):
            if not paintAt(app, row, col):
                return


# ---------------------------------------------------------------------------
# Title screen
# ---------------------------------------------------------------------------

FOOD_CHAIN = ('Plant', 'Herbivore', 'Predator', 'Corpse', 'Scavenger')
FOOD_CHAIN_LINKS = ('eaten by', 'eaten by', 'dies as', 'eaten by')


def titleButtons(app):
    options = (('Play levels', 'screen levels'), ('Sandbox', 'level 0'),
               ('How to play', 'help'))
    buttons = []
    for i in range(len(options)):
        label, action = options[i]
        buttons.append(Button(label, action, app.width / 2 - 110,
                              390 + i * 52, 220, 40))
    return buttons


def drawFoodChain(centerX, centerY):
    """Draw the food chain as colored circles joined by labeled arrows."""
    spacing = 150
    middle = (len(FOOD_CHAIN) - 1) / 2
    for i in range(len(FOOD_CHAIN)):
        x = centerX + (i - middle) * spacing
        drawCircle(x, centerY, 24, fill=speciesNamed(FOOD_CHAIN[i]).color)
        drawLabel(FOOD_CHAIN[i], x, centerY + 40, size=14, bold=True,
                  fill=PALETTE['text'])
        if i < len(FOOD_CHAIN_LINKS):
            drawLine(x + 32, centerY, x + spacing - 32, centerY,
                     fill=PALETTE['muted'], lineWidth=2, arrowEnd=True)
            drawLabel(FOOD_CHAIN_LINKS[i], x + spacing / 2, centerY - 14,
                      size=11, fill=PALETTE['muted'])
    # Herbivores die as corpses too: a bent arrow under the row.
    herbivoreX = centerX + (FOOD_CHAIN.index('Herbivore') - middle) * spacing
    corpseX = centerX + (FOOD_CHAIN.index('Corpse') - middle) * spacing
    top, bottom = centerY + 54, centerY + 82
    drawLine(herbivoreX, top, herbivoreX, bottom, fill=PALETTE['muted'],
             lineWidth=2)
    drawLine(herbivoreX, bottom, corpseX, bottom, fill=PALETTE['muted'],
             lineWidth=2)
    drawLine(corpseX, bottom, corpseX, top, fill=PALETTE['muted'],
             lineWidth=2, arrowEnd=True)
    drawLabel('dies as', (herbivoreX + corpseX) / 2, bottom + 12, size=11,
              fill=PALETTE['muted'])


def title_redrawAll(app):
    drawBackground(app)
    centerX = app.width / 2
    drawLabel('Ecosystem Life', centerX, 110, size=46, bold=True,
              fill=PALETTE['text'])
    drawLabel("Conway's Game of Life, grown into a food chain", centerX,
              158, size=16, fill=PALETTE['muted'])
    drawFoodChain(centerX, 270)
    for button in titleButtons(app):
        button.draw(app)
    drawLabel('Press H on any screen for controls and grading shortcuts',
              centerX, app.height - 30, size=12, fill=PALETTE['muted'])


def title_onMouseMove(app, mouseX, mouseY):
    app.mouseX, app.mouseY = mouseX, mouseY


def title_onMousePress(app, mouseX, mouseY):
    app.mouseX, app.mouseY = mouseX, mouseY
    pressButtons(app, titleButtons(app))


def title_onKeyPress(app, key):
    pressShortcut(app, key)


# ---------------------------------------------------------------------------
# Level-select screen
# ---------------------------------------------------------------------------

def levelsButtons(app):
    cardWidth, cardHeight = 260, 340
    total = LEVEL_COUNT * cardWidth + (LEVEL_COUNT - 1) * MARGIN
    left = (app.width - total) / 2
    buttons = []
    for i in range(LEVEL_COUNT):
        level = app.menuLevels[i]
        buttons.append(LevelCard(level, level.number in app.completed,
                                 left + i * (cardWidth + MARGIN), 110,
                                 cardWidth, cardHeight))
    centerX = app.width / 2
    buttons.append(Button('Sandbox', 'level 0', centerX - 230, 480, 220, 40))
    buttons.append(Button('Back', 'screen title', centerX + 10, 480, 220,
                          40))
    return buttons


def levels_redrawAll(app):
    drawBackground(app)
    centerX = app.width / 2
    drawLabel('Choose a level', centerX, 52, size=28, bold=True,
              fill=PALETTE['text'])
    drawLabel('Each level has its own kind of goal and a limited budget of '
              'placements.', centerX, 84, size=13, fill=PALETTE['muted'])
    for button in levelsButtons(app):
        button.draw(app)


def levels_onMouseMove(app, mouseX, mouseY):
    app.mouseX, app.mouseY = mouseX, mouseY


def levels_onMousePress(app, mouseX, mouseY):
    app.mouseX, app.mouseY = mouseX, mouseY
    pressButtons(app, levelsButtons(app))


def levels_onKeyPress(app, key):
    if key == 'escape':
        goToScreen(app, 'title')
    else:
        pressShortcut(app, key)


# ---------------------------------------------------------------------------
# Help screen
# ---------------------------------------------------------------------------

HELP_CONTROLS = (('Left drag', 'Paint with the selected brush'),
                 ('Right drag', 'Fill a rectangle with the brush'),
                 ('Space', 'Play or pause'),
                 ('S', 'Step one generation'),
                 ('Up / Down', 'Change the speed'),
                 ('Z', 'Select the next brush'),
                 ('R', 'Restart the level'),
                 ('Esc', 'Back to the title screen'))
HELP_SHORTCUTS = (('1 / 2 / 3', 'Jump to level 1, 2 or 3'),
                  ('0', 'Jump to the sandbox'),
                  ('F', 'Fast-forward 50 generations'),
                  ('W / L', 'Force a win or a loss'),
                  ('H', 'Open or close this screen'))


def seasonsText():
    parts = []
    for name, growth in SEASONS:
        parts.append(f'{name} x{growth}')
    return (', '.join(parts) + f' plant growth, {SEASON_LENGTH} '
            'generations each. Only some levels have seasons.')


def helpButtons(app):
    return [Button('Back', 'back', app.width / 2 - 110, app.height - 60,
                   220, 40)]


def help_redrawAll(app):
    drawBackground(app)
    drawLabel('How to play', app.width / 2, 40, size=28, bold=True,
              fill=PALETTE['text'])
    left, y = 50, 76
    drawLabel('The food chain', left, y, align='left-top', size=16,
              bold=True, fill=PALETTE['accent'])
    y += 28
    for species in SPECIES:
        y = drawLegendRow(species.color, species.name, species.summary,
                          left, y, 50)
    y = drawLegendRow(ZONE_COLORS[FERTILE], 'Fertile',
                      'Doubles plant growth.', left, y, 50)
    y = drawLegendRow(ZONE_COLORS[TOXIC], 'Toxic',
                      'Nothing is born or sprouts here.', left, y, 50)
    drawLegendRow(None, 'Seasons', seasonsText(), left, y, 50)

    left, y = 540, 76
    for heading, rows in (('Controls', HELP_CONTROLS),
                          ('Grading shortcuts', HELP_SHORTCUTS)):
        drawLabel(heading, left, y, align='left-top', size=16, bold=True,
                  fill=PALETTE['accent'])
        y += 28
        for name, text in rows:
            y = drawLegendRow(None, name, text, left - 22, y, 34)
        y += 16
    for button in helpButtons(app):
        button.draw(app)


def help_onMouseMove(app, mouseX, mouseY):
    app.mouseX, app.mouseY = mouseX, mouseY


def help_onMousePress(app, mouseX, mouseY):
    app.mouseX, app.mouseY = mouseX, mouseY
    pressButtons(app, helpButtons(app))


def help_onKeyPress(app, key):
    if key == 'escape' or key == 'h':
        doAction(app, 'back')
    else:
        pressShortcut(app, key)


# ---------------------------------------------------------------------------
# Game screen: board, overlays and the side panel
# ---------------------------------------------------------------------------

def controlsTop(app):
    """Return the y of the first control row, below the brush buttons
    (two per row)."""
    brushRows = (len(app.level.brushes()) + 1) // 2
    return PANEL_Y['brushes'] + brushRows * ROW_SPACING + 12


def gameButtons(app):
    """Return the panel's brush and control buttons for the current state."""
    left = panelLeft(app)
    half = (PANEL_WIDTH - GAP) / 2
    buttons = []
    brushes = app.level.brushes()
    for i in range(len(brushes)):
        buttons.append(BrushButton(brushes[i], left + (i % 2) * (half + GAP),
                                   PANEL_Y['brushes'] + (i // 2) *
                                   ROW_SPACING, half, BUTTON_HEIGHT))
    y = controlsTop(app)
    if app.isRunning:
        playLabel = 'Pause'
    else:
        playLabel = 'Play'
    buttons.append(Button(playLabel, 'play', left, y, half, BUTTON_HEIGHT))
    buttons.append(Button('Step', 'step', left + half + GAP, y, half,
                          BUTTON_HEIGHT))
    y += ROW_SPACING
    buttons.append(Button('-', 'slower', left, y, 44, BUTTON_HEIGHT))
    buttons.append(Button('+', 'faster', left + PANEL_WIDTH - 44, y, 44,
                          BUTTON_HEIGHT))
    y += ROW_SPACING
    third = (PANEL_WIDTH - 2 * GAP) / 3
    options = (('Restart', 'restart'), ('Help', 'help'),
               ('Menu', 'screen title'))
    for i in range(len(options)):
        label, action = options[i]
        buttons.append(Button(label, action, left + i * (third + GAP), y,
                              third, BUTTON_HEIGHT))
    return buttons


def cellColor(world, row, col, layer):
    """Return the fill of one cell in a layer ('zones' or 'cells'), or
    None to let the board background show."""
    if layer == 'zones':
        zone = world.zones[row][col]
        if zone == NORMAL:
            return None
        return ZONE_COLORS[zone]
    creature = world.cells[row][col]
    if creature is None:
        return None
    elif creature.name == 'Plant' and world.zones[row][col] == FERTILE:
        return FERTILE_PLANT_COLOR
    return creature.color


def drawRuns(app, layer):
    """Draw one rect per horizontal run of same-colored cells in a layer,
    instead of one rect per cell, to keep the shape count low."""
    world = app.level.world
    for row in range(world.rows):
        col = 0
        while col < world.cols:
            color = cellColor(world, row, col, layer)
            start = col
            while (col < world.cols and
                    cellColor(world, row, col, layer) == color):
                col += 1
            if color is not None:
                x, y, width, height = areaPixels(app, row, row + 1, start,
                                                 col)
                drawRect(x, y, width, height, fill=color)


def drawToxicOutlines(app):
    """Outline each creature on toxic ground in purple. The creature keeps
    its own color, so the species stay easy to tell apart."""
    world = app.level.world
    for row in range(world.rows):
        for col in range(world.cols):
            if (world.zones[row][col] == TOXIC and
                    world.cells[row][col] is not None):
                x, y, width, height = areaPixels(app, row, row + 1, col,
                                                 col + 1)
                drawRect(x, y, width, height, fill=None,
                         border=TOXIC_OUTLINE, borderWidth=3)


def drawBoard(app):
    world = app.level.world
    left, top, width, height = areaPixels(app, 0, world.rows, 0, world.cols)
    drawRect(left, top, width, height, fill=ZONE_COLORS[NORMAL])
    drawRuns(app, 'zones')
    drawRuns(app, 'cells')
    drawToxicOutlines(app)  # Shows the toxic ground under creatures.
    size = boardLayout(app)[2]
    # Skip grid lines on tiny cells so the board stays legible.
    if size >= 6:
        for row in range(1, world.rows):
            drawLine(left, top + row * size, left + width, top + row * size,
                     fill=PALETTE['grid'])
        for col in range(1, world.cols):
            drawLine(left + col * size, top, left + col * size, top + height,
                     fill=PALETTE['grid'])
    drawRect(left, top, width, height, fill=None, border=PALETTE['border'],
             borderWidth=2)


def drawInspector(app):
    """Outline the cell under the mouse and describe it in a tooltip."""
    cell = getCell(app, app.mouseX, app.mouseY)
    if cell is None or app.rectStart is not None:
        return
    row, col = cell
    world = app.level.world
    x, y, width, height = areaPixels(app, row, row + 1, col, col + 1)
    drawRect(x, y, width, height, fill=None, border=PALETTE['text'],
             borderWidth=2)
    creature = world.cells[row][col]
    if creature is None:
        title = 'Empty'
    else:
        title = creature.describe()
    detail = f'{world.zones[row][col]} ground   row {row}, col {col}'
    boxWidth, boxHeight = 236, 42
    boardLeft, boardTop, boardWidth, boardHeight = areaPixels(
        app, 0, world.rows, 0, world.cols)
    boxX = x + width + 10
    if boxX + boxWidth > boardLeft + boardWidth:
        boxX = x - 10 - boxWidth  # Flip to the left near the right edge.
    boxY = min(y, boardTop + boardHeight - boxHeight)
    drawRect(boxX, boxY, boxWidth, boxHeight, fill=PALETTE['text'],
             opacity=90)
    drawLabel(title, boxX + 10, boxY + 13, align='left', size=12, bold=True,
              fill='white')
    drawLabel(detail, boxX + 10, boxY + 30, align='left', size=11,
              fill='white')


def drawRectPreview(app):
    """Outline the right-drag rectangle and label how many cells it has."""
    if app.rectStart is None:
        return
    top, bottom, left, right = rectArea(app.rectStart, app.rectEnd)
    x, y, width, height = areaPixels(app, top, bottom, left, right)
    drawRect(x, y, width, height, fill=None, border=PALETTE['accent'],
             borderWidth=3)
    cells = (bottom - top) * (right - left)
    drawLabel(f'{cells} cells', x + width / 2, max(y - 10, 8), size=12,
              bold=True, fill=PALETTE['accent'])


def drawMessage(app):
    if app.messageTimer > 0:
        world = app.level.world
        left, top, width, height = areaPixels(app, 0, world.rows, 0,
                                              world.cols)
        centerX, y = left + width / 2, top + height - 34
        drawRect(centerX - 140, y - 16, 280, 32, fill=PALETTE['lost'])
        drawLabel(app.message, centerX, y, size=14, bold=True, fill='white')


def drawSparkline(counts, box, color):
    """Draw the last GRAPH_LENGTH counts as a filled area, scaled to their
    max. The area is one polygon, rather than a line per point, to keep
    the shape count low."""
    left, top, width, height = box
    drawRect(left, top, width, height, fill=ZONE_COLORS[NORMAL],
             border=PALETTE['border'])
    recent = counts[-GRAPH_LENGTH:]
    if len(recent) < 2:
        return
    maxCount = max(recent + [1])
    points = []
    for i in range(len(recent)):
        x, y = graphPoint(i, recent[i], maxCount, box)
        points += [x, y]
    # Close the area along the line where a count of 0 would be drawn.
    baseline = graphPoint(0, 0, maxCount, box)[1]
    points += [points[-2], baseline, left, baseline]
    drawPolygon(*points, fill=color, opacity=70)


def drawGoalProgress(app, left):
    goal = app.level.goal
    world = app.level.world
    y = PANEL_Y['progress']
    if goal.hasTarget:
        drawBar(left, y, PANEL_WIDTH, 10, goal.progress(world),
                PALETTE['accent'])
    drawLabel(goal.status(world), left, y + 18, align='left-top', size=12,
              bold=True, fill=PALETTE['text'])
    drawLabel(goal.clock(world), left, y + 36, align='left-top', size=12,
              fill=PALETTE['muted'])


def drawSeason(app, left):
    world = app.level.world
    name, growth = world.season()
    y = PANEL_Y['season']
    drawLabel(f'{name}: plant growth x{growth}', left, y, align='left-top',
              size=12, bold=True, fill=PALETTE['text'])
    if world.seasonsOn:
        fraction = (world.generation % SEASON_LENGTH) / SEASON_LENGTH
        drawBar(left + PANEL_WIDTH - 70, y + 3, 70, 8, fraction,
                PALETTE['muted'])


def drawPopulation(app, left):
    """Draw each species' color, name, count and recent history."""
    world = app.level.world
    counts = world.countAll()
    y = PANEL_Y['population']
    drawLabel('Population', left, y, align='left-top', size=13, bold=True,
              fill=PALETTE['text'])
    drawLabel(f'last {GRAPH_LENGTH} generations', left + PANEL_WIDTH, y + 2,
              align='right-top', size=11, fill=PALETTE['muted'])
    for i in range(len(SPECIES)):
        species = SPECIES[i]
        rowTop = y + 22 + i * 26
        drawRect(left, rowTop + 5, 12, 12, fill=species.color)
        drawLabel(species.name, left + 18, rowTop + 11, align='left',
                  size=12, fill=PALETTE['text'])
        drawLabel(str(counts[species.name]), left + 118, rowTop + 11,
                  align='right', size=12, bold=True, fill=PALETTE['text'])
        drawSparkline(world.history[species.name],
                      (left + 128, rowTop, PANEL_WIDTH - 128, 22),
                      species.color)


def drawPanel(app):
    left = panelLeft(app)
    drawRect(left - 12, MARGIN - 12, PANEL_WIDTH + 24,
             app.height - 2 * MARGIN + 24, fill=PALETTE['panel'],
             border=PALETTE['border'])
    drawLabel(app.level.title(), left, MARGIN, align='left-top', size=18,
              bold=True, fill=PALETTE['text'])
    drawWrapped(app.level.goal.describe(), left, PANEL_Y['goal'], 40, 12,
                PALETTE['text'])
    drawGoalProgress(app, left)
    drawSeason(app, left)
    drawPopulation(app, left)
    for button in gameButtons(app):
        button.draw(app)
    drawLabel(f'Speed {SPEEDS[app.speedIndex]} gen/s',
              left + PANEL_WIDTH / 2,
              controlsTop(app) + ROW_SPACING + BUTTON_HEIGHT / 2,
              size=13, bold=True, fill=PALETTE['text'])


def drawGame(app, showInspector):
    drawBackground(app)
    drawBoard(app)
    if showInspector:
        drawInspector(app)
    drawRectPreview(app)
    drawMessage(app)
    drawPanel(app)


def game_redrawAll(app):
    drawGame(app, True)


def game_onStep(app):
    # onStep runs FRAMES_PER_SECOND times a second. stepTimer adds the
    # speed each frame, and a generation passes per FRAMES_PER_SECOND, so
    # speeds below it skip frames.
    if app.messageTimer > 0:
        app.messageTimer -= 1
    if app.isRunning:
        app.stepTimer += SPEEDS[app.speedIndex]
        while app.stepTimer >= FRAMES_PER_SECOND and app.screen == 'game':
            app.stepTimer -= FRAMES_PER_SECOND
            advance(app)


def game_onMouseMove(app, mouseX, mouseY):
    app.mouseX, app.mouseY = mouseX, mouseY


def game_onMousePress(app, mouseX, mouseY, button):
    # button: 0 = left (paint or press a button), 2 = right (rectangle).
    app.mouseX, app.mouseY = mouseX, mouseY
    if button == 0 and pressButtons(app, gameButtons(app)):
        return
    cell = getCell(app, mouseX, mouseY)
    if cell is None:
        return
    if button == 0:
        paintAt(app, cell[0], cell[1])
    elif button == 2:
        app.rectStart = app.rectEnd = cell


def game_onMouseDrag(app, mouseX, mouseY, buttons):
    # buttons lists every held button, e.g. [0], [2] or [0, 2].
    app.mouseX, app.mouseY = mouseX, mouseY
    if 0 in buttons:
        cell = getCell(app, mouseX, mouseY)
        if cell is not None:
            paintAt(app, cell[0], cell[1])
    if 2 in buttons and app.rectStart is not None:
        app.rectEnd = getClampedCell(app, mouseX, mouseY)


def game_onMouseRelease(app, mouseX, mouseY, button):
    if button == 2 and app.rectStart is not None:
        # Drag events are throttled, so take the corner from the release.
        app.rectEnd = getClampedCell(app, mouseX, mouseY)
        fillRect(app, app.rectStart, app.rectEnd)
        app.rectStart = app.rectEnd = None


def game_onKeyPress(app, key):
    if key in GAME_KEYS:
        doAction(app, GAME_KEYS[key])
    else:
        pressShortcut(app, key)


# ---------------------------------------------------------------------------
# Result screen: the finished game, dimmed, under a summary card
# ---------------------------------------------------------------------------

def resultButtons(app):
    options = [('Retry', 'restart')]
    if app.result == 'won' and app.level.number < LEVEL_COUNT:
        options.append(('Next level', 'next'))
    options.append(('Levels', 'screen levels'))
    width = 120
    total = len(options) * width + (len(options) - 1) * GAP
    left = app.width / 2 - total / 2
    buttons = []
    for i in range(len(options)):
        label, action = options[i]
        buttons.append(Button(label, action, left + i * (width + GAP),
                              app.height / 2 + 60, width, 36))
    return buttons


def result_redrawAll(app):
    drawGame(app, False)
    drawRect(0, 0, app.width, app.height, fill='black', opacity=35)
    centerX, centerY = app.width / 2, app.height / 2
    drawRect(centerX - 220, centerY - 120, 440, 240, fill=PALETTE['panel'],
             border=PALETTE['border'], borderWidth=2)
    if app.result == 'won':
        heading, color = 'Level complete!', PALETTE['accent']
    else:
        heading, color = 'Level failed', PALETTE['lost']
    drawLabel(heading, centerX, centerY - 82, size=28, bold=True, fill=color)
    drawLabel(app.resultText, centerX, centerY - 44, size=14,
              fill=PALETTE['text'])
    world = app.level.world
    drawLabel(f'{app.level.title()}   |   generation {world.generation}'
              f'   |   {app.level.placements} placements', centerX,
              centerY - 14, size=12, fill=PALETTE['muted'])
    drawLabel(app.level.goal.status(world), centerX, centerY + 12, size=12,
              fill=PALETTE['muted'])
    for button in resultButtons(app):
        button.draw(app)


def result_onMouseMove(app, mouseX, mouseY):
    app.mouseX, app.mouseY = mouseX, mouseY


def result_onMousePress(app, mouseX, mouseY):
    app.mouseX, app.mouseY = mouseX, mouseY
    pressButtons(app, resultButtons(app))


def result_onKeyPress(app, key):
    if key == 'r':
        doAction(app, 'restart')
    elif key == 'escape':
        goToScreen(app, 'levels')
    else:
        pressShortcut(app, key)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main():
    runAppWithScreens(initialScreen='title', width=WINDOW_WIDTH,
                      height=WINDOW_HEIGHT)


if __name__ == '__main__':
    main()
