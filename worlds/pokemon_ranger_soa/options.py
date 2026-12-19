import logging
from dataclasses import dataclass, fields
from typing import Any, cast, Dict

from BaseClasses import PlandoOptions
from Options import (
    Choice,
    OptionGroup,
    PerGameCommonOptions,
    Range,
    OptionList,
    OptionError,
    OptionDict,
    OptionSet,
    OptionCounter,
    Option,
)
from .data import data, QUESTS_TABLE
from ..AutoWorld import World


class GoalKeys:
    mission = "mission_clear"
    quest = "quest_clear"
    capture = "capture_count"


class Goals(OptionSet):
    __doc__ = f"""
    The goal type for when the game is considered complete.
    Goals can be combined.
    
    options: {GoalKeys.mission}, {GoalKeys.quest}, {GoalKeys.capture}
    Warning: capture goals are VERY slow in generation
    """
    display_name = "Goal type"
    valid_keys = frozenset({GoalKeys.mission, GoalKeys.quest, GoalKeys.capture})
    preset_none = frozenset({GoalKeys.mission})
    preset_all = valid_keys
    default = preset_none

    def __eq__(self, other: Any) -> bool:
        if isinstance(other, OptionSet):
            return set(self.value) == other.value
        if isinstance(other, OptionList):
            return set(self.value) == set(other.value)
        else:
            return cast(bool, self.value == other)

    def verify(
        self,
        world: type[World],
        player_name: str,
        plando_options: PlandoOptions,
    ) -> None:
        super().verify(world, player_name, plando_options)


class MissionClearTarget(Choice):
    """
    Must be set at all times. Indicates how far
    into the game you will play. Will require beating the
    mission for mission_clear

    Pokémon and maps after the mission goal will
    NOT be randomized, nor be locations.
    To play as much of the game randomized as possible set it to the highest
    included goal target, currently
    execute_operation_brighton.
    """

    display_name = "Mission clear target"

    # option_graduate_school = 0
    option_investigate_the_marine_cave = 2
    option_fight_the_forest_fire = 3
    option_destroy_the_strange_machines = 4
    option_recover_a_key_from_sharpedo = 5
    option_seek_the_origin_of_the_quake = 6
    option_teach_at_ranger_school = 7
    option_look_for_missing_barlow = 8
    option_support_sven_at_the_ruins = 9
    option_get_the_blue_gem = 10
    option_get_the_red_gem = 11
    option_rescue_wailord = 12
    option_reveal_the_hideout_secrets = 13
    option_get_the_yellow_gem = 14
    option_protect_ranger_union_hq = 15
    option_execute_operation_brighton = 16

    default = option_execute_operation_brighton


class QuestClearTarget(Range):
    """
    Amount of quests required to clear to complete the game if
    quest clear is one of the goals.
    Ignored otherwise.
    Errors if mission_clear_target does not
    enable access to enough quests.
    Requires capture_card and partnersanity to be set to sanity
    """

    display_name = "Quest clear target"

    range_start = 1
    range_end = 40
    default = 4


class CapturePercentTarget(Range):
    """
    Percentage of Pokémon required to be captured in the browser
    to complete the game if this is set as goal.
    A max of 270 Pokémon might be required to catch.

    WARNING: VERY slow on generation
    """

    display_name = "Capture percent target"
    range_start = 1
    range_end = 100
    default = 30


class CaptureRankCountTarget(Range):
    """
    Amount of Pokémon that must be captured at the specified
    rank to complete the game if this is set as goal.
    """

    display_name = "Capture rank count target"
    range_start = 1
    range_end = 269
    default = 30


class CaptureRankRankTarget(Choice):
    """
    The rank at which each Pokémon must
    at least be captured in the browser if this is set as goal.

    C is not available as this would be equivalent
    to capturing the Pokémon regularly.
    """

    display_name = "Capture rank rank target"

    option_B = 0
    option_A = 1
    option_S = 2

    default = option_A


class LevelUpItem(Choice):
    """
    Lets you choose if level up is locked behind a level up item.
    Level cap: Progressive level increases the level cap
    Separate: Progressive Energy and Progressive Strength increase the stats associated to level independently.
        Levelling up vanilla is not possible
    Together: Progressive level raises your level
    """

    auto_display_name = True

    option_vanilla = 0
    option_level_cap = 1
    option_separate = 2
    option_together = 3

    default = option_vanilla


class LevelUpItemMax(Range):
    """
    Sets the maximum level achievable
    with level up items enabled.
    """

    range_start = 5
    range_end = 99

    default = 99


class LevelUpItemPercent(Range):
    """
    Used to determine the amount of level
    up related items, and the increment they level up.
    If max is 20, and percent 100, one Progressive Level
    will level to 20. For percent 20, it will be
    4 -> 8 -> 12 -> 16 -> 20

    Will be automatically adjusted if not enough
    available locations.
    """

    auto_display_name = True

    range_start = 1
    range_end = 100

    default = 1


class RankUpItem(Choice):
    """
    Rank up influences the party size limit and impacts Power Charge stages.

    Vanilla: Rank up happens as vanilla
    Item: Progressive Rank up relevant ranks - 4 items
    """

    #      Item_all: Progressive Rank up each rank - 10 items

    auto_display_name = True

    option_vanilla = 0
    option_item = 1
    # option_item_all = 2

    default = option_vanilla


class StylerModelItem(Choice):
    """
    Determines if stylers are unlocked as item or vanilla
    Vanilla: Styler unlocks happen as vanilla
    Item: Progressive Styler
    """

    auto_display_name = True

    option_vanilla = 0
    option_item = 1

    default = option_vanilla


class FieldMoveItem(Choice):
    """
    If this is on, all Field moves are locked
    behind their respective items.
    Not all field moves might be included as item
    based on available locations and will always be locked.
    """

    auto_display_name = True

    option_vanilla = 0
    option_item = 1
    option_item_exclude_fly = 2

    default = option_vanilla


class CaptureCardSanity(Choice):
    """
    Determines if styler upgrades (capture cards) are unlocked by completing quests or as items
    Vanilla: Styler upgrades are vanilla, these quests will not be locations
    Sanity: quest rewards are randomized
    Item: items are added to the filler pool, quests are not locations.
    """

    auto_display_name = True

    option_vanilla = 0
    option_sanity = 1
    option_item = 2

    default = option_vanilla


class PartnerSanity(Choice):
    """
    Determines if partners are unlocked as item or vanilla
    The first partner is always unlocked as vanilla.
    Vanilla: Partner unlocks happen as vanilla, partner quests will not be locations
    Sanity: Unlock Partner XXX unlocks the partners in partner farm, quest rewards are randomized
    Item: items are added to the filler pool, quests are not locations.
    """

    auto_display_name = True

    option_vanilla = 0
    option_sanity = 1
    option_item = 2

    default = option_vanilla


class PokemonRSOADeathLink(Choice):
    """
    When you die, everyone who enabled death link dies. Of course, the reverse is true too.
    In Pokémon Ranger: Shadows of Almia, reaching 0 energy in combat or on the overworld sends a Death.
    Death Links will reduce your energy according to the configured damage.

    false and true function like any Death Link setting would.
    true_max_energy_on_death will reset your energy to its maximum after dying,
    either by Death Link or normally. This options aims to offset a
    difficult death spiral by saving somewhere on 1 energy.

    Can be toggled via in-game console command "/deathlink".
    """

    display_name = "Death Link"
    rich_text_doc = True

    option_false = 0
    option_true = 1
    option_true_max_energy_on_death = 2

    default = option_false


class DeathlinkDamage(Range):
    """
    Due to the punishing nature of deathlink in this game, whiting out back to your last
    save location, forcing you to actually use the save machines, deathlink
    will instead deal damage equal to a percentage of your total energy, rounded up.
    Set this to 100 to have deathlink auto kill you
    """

    display_name = "Death link health loss"
    range_start = 1
    range_end = 100
    default = 40


class RandomizePokemonEncounters(Choice):
    """
    Randomizes wild Pokémon encounters and static
    story/quest encounters.
    Not all wild or static encounters are necessarily included
    at the time due to technical limitations.

    mostly bidoof is a meme option that will turn most
    encounters into a bidoof, leaving only minimal placements
    to beat the story and most quests. This will limit the possible locations severely.
    """

    auto_display_name = True

    option_vanilla = 0
    option_full_random = 1
    option_mostly_bidoof = 2

    default = option_full_random


class RandomizePokemonEtc(Choice):
    """
    Randomizes Pokémon that exist on the overworld that exist as NPC's,
    and you are not able to battle with.
    Not every NPC Pokémon is/will be randomized.
    """

    auto_display_name = True

    option_vanilla = 0
    option_full_random = 1

    default = option_full_random


class RandomizePartners(Choice):
    """
    Randomizes partner Pokémon species.
    Allows randomizing all partners including quest partners,
    or simply randomizing the starter species.

    When randomizing partners a new version of the species
    is introduced that can not use a field move. Its
    HP and EXP is changed, such that any Pokémon is catchable.
    The original species is still available in the wild, and
    the vanilla partner species are available in the wild.
    """

    auto_display_name = True

    option_vanilla = 0
    option_all_random = 1
    option_starter_only = 2
    default = option_all_random


partner_blacklist = {
    238,  # wailord
}


class PartnerStarters(OptionList):
    """
    Allows setting 0 - 3 of the starters' species.
    It is used like ["Gardevoir", "Riolu"] to have a Gardevoir
    and Riolu be 2 of the 3 starters to choose from, with the other
    being determined fully randomly.

    Wailord is blacklisted as possible starter.

    Both the list and randomly chosen mons can include duplicates.
    """

    auto_display_name = True

    valid_keys_casefold = True
    valid_keys = [
        data.name.casefold()
        for i, data in data.species.items()
        if i not in partner_blacklist
    ]

    def verify(
        self, world: type[World], player_name: str, plando_options: PlandoOptions
    ) -> None:
        super().verify(world, player_name, plando_options)

        errors = []

        if len(self.value) > 3:
            errors.append(
                f"A maximum of 3 starters can be listed. {len(self.value)} have been given."
            )

        if len(errors) != 0:
            errors = [
                f"For option {getattr(self, 'display_name', self)} of player {player_name}:"
            ] + errors
            raise OptionError("\n".join(errors))


class Partners(OptionList):
    """
    Allows setting 0 - (15-18) of the partner species.
    It is used like ["Gardevoir", "Riolu"] to have a Gardevoir
    and Riolu be 2 of the partners that appear in the game, with the other
    being determined fully randomly.

    If any starters are specified, the max length of partners is reduced.
    If starters length is less than 3, it first rolls unspecified partners
    to lengthen this list to its max, and then randomly selects partners from
    that to be starters.
    So if you specify as starters ["Gardevoir", "Riolu"], and as partners
    ["Gible", "Meowth"], it will pad this list to ["Gible", "Meowth", ??, ??, ??, ...]
    and randomly choose one of those to be a starter.

    Wailord is blacklisted as possible partner.

    Both the list and randomly chosen mons can include duplicates.
    """

    auto_display_name = True

    valid_keys_casefold = True
    valid_keys = [
        data.name.casefold()
        for i, data in data.species.items()
        if i not in partner_blacklist
    ]

    def verify(
        self, world: type[World], player_name: str, plando_options: PlandoOptions
    ) -> None:
        super().verify(world, player_name, plando_options)

        errors = []

        if len(self.value) > 18:
            errors.append(
                f"A maximum of 18 starters can be set. {len(self.value)} have been given."
            )

        if len(errors) != 0:
            errors = [
                f"For option {getattr(self, 'display_name', self)} of player {player_name}:"
            ] + errors
            raise OptionError("\n".join(errors))


class RandomizeTargetFieldMove(Choice):
    auto_display_name = True

    option_vanilla = 0
    option_full_random = 1
    option_same_level = 2

    default = option_vanilla


class BlacklistRandomMons(OptionDict):
    """
    Species to exclude from encounters and partner selection.

    Mandatory wild encounters, for field moves, mission or quests
    will either be removed from the blacklist or have minimal instances
    stay in one vanilla location.

    wild: Species blacklisted from wild encounters.
    static: Species blacklisted from story encounters.
    partner: Species blacklisted as partners.
        Does not
    static_same_as_wild: If enabled, the wild blacklist
        is also used for static encounters.
    partner_same_as_wild: If enabled, the wild blacklist
        is also used for random partners blacklist.

    Hippowdon is blacklisted by default due to its burrow AI
        being broken on multiple maps. The vanilla Hippodown will
        always be included.
    """

    display_name = "Random Encounter Blacklist"

    valid_keys = {
        "wild",
        "static",
        "partner",
        "static_same_as_wild",
        "partner_same_as_wild",
    }

    default = {
        "wild": ["Hippowdon"],
        "static": [],
        "partner": [],
        "static_same_as_wild": 0,
        "partner_same_as_wild": 0,
    }

    def verify(
        self,
        world: type[World],
        player_name: str,
        plando_options: PlandoOptions,
    ) -> None:
        super().verify(world, player_name, plando_options)

        errors = []

        wild = self.value.get("wild", [])
        static = self.value.get("static", [])
        partner = self.value.get("partner", [])

        name_to_id = {
            species.name.casefold(): species_id
            for species_id, species in data.species.items()
        }

        for key, species_list in (
            ("wild", wild),
            ("static", static),
            ("partner", partner),
        ):
            if not isinstance(species_list, list):
                errors.append(f"'{key}' must be a list of species names.")
                continue

            for species in species_list:
                if not isinstance(species, str):
                    errors.append(
                        f"Invalid entry in '{key}': {species!r} "
                        "must be a species name."
                    )
                elif species.casefold() not in name_to_id:
                    errors.append(f"Unknown species in '{key}': {species!r}.")
        if errors:
            raise OptionError(
                f"For option {self.display_name} "
                f"of player {player_name}:\n" + "\n".join(errors)
            )
        for key in ("wild", "static", "partner"):
            self.value[key] = [
                name_to_id[name.casefold()] for name in self.value.get(key, [])
            ]

    def get_blacklist(self, encounter_type: str) -> list[int]:
        """returns a list of browser ids"""
        if encounter_type not in {"wild", "static", "partner"}:
            raise ValueError(f"Unknown blacklist type: {encounter_type}")

        if encounter_type == "static" and self.value.get("static_same_as_wild", False):
            species = self.value.get("wild", [])
        elif encounter_type == "partner" and self.value.get(
            "partner_same_as_wild", False
        ):
            species = self.value.get("wild", [])
        else:
            species = self.value.get(encounter_type, [])

        return species


class TrapsPercentage(Range):
    """
    The percentage of randomly generated filler items being replaced by a trap item.
    """

    display_name = "Traps Probability"
    range_start = 0
    range_end = 100

    default = 0


ALL_TRAPS = ["Gender Swap", "Invisibility", "Party replaced"]


class TrapDistribution(OptionCounter):
    """
    Specify the weighted chance of rolling individual traps when rolling a trap.
    A trap on "200" will be twice as likely to roll compared to a trap on "100". A trap on "10" will be 10% as likely.
    You can use weight "0" to disable this trap entirely. The maximum weight is 1000, for x10 chance
    """

    internal_name = "trap_distribution"
    display_name = "Trap Distribution"
    default_weight = 100
    min = 0
    max = 1000
    valid_keys = frozenset(ALL_TRAPS)
    default = {trap: 100 for trap in ALL_TRAPS} | {"Party replaced": 40}


AUTO_TEXT_OPTIONS = ["auto_advance", "auto_close"]


class UniversalTrackerDeferredEvents(Choice):
    """
    Determines how universal tracker shows what is possible
    to do beyond the mission you are currently doing.
    Each setting will be explained given the following example;

    You are doing "mission 2, Marine Cave", and are able to complete
    "mission 5, Recover a Key from Sharpedo!" because you have all required field moves.

    - off: Every reachable location in logic between missions 2 and 6
        are shown as in logic. Locations beyond your combat level are shown as out of logic.
    - out_of_logic: Every reachable location past mission 2 is shown as out of logic,
        including the mission clears. After completing mission 2, locations in mission 3
        are moved from out of logic to in logic if you have their required combat level.
    - hidden: Every reachable location beyond your current mission objective is not shown in Universal Tracker.
        Every location displayed is reachable before or during completing your current mission.
        After completing mission 2, reachable locations in mission 3 are added to the tracker page.
        Locations that are beyond your current combat level are added as out of logic.

    The option to choose is up to preference, in an asyc out_of_logic and off can give a clear image
    of what is possible in your session, while in a sync out_of_logic and hidden give a clearer image of what
    you need to do before moving to the next mission.
    """

    auto_display_name = True

    option_off = 0
    option_out_of_logic = 1
    option_hidden = 2

    default = option_out_of_logic


class AutoTextPatch(OptionCounter):
    """
    A patch that automatically advances textboxes and closes them
    even without any input. Still allows manually advancing for faster.
    Leave both at -1 to not use this patch.
    0 is the minimal value, instantly advancing and closing text,
    255 is the maximum allowed, and the slowest

    a value of 160 is around ~5 seconds (rough estimate at normal speed)
    If one of the two is -1 it will be set to the max instead.
    A custom command exists that allows adjusting the values
    in session if it is turned on.
    """

    min = -1
    max = 0xFF
    valid_keys = frozenset(AUTO_TEXT_OPTIONS)
    default = {op: -1 for op in AUTO_TEXT_OPTIONS}


GLOW_OPTIONS = ("player", "wild", "npc", "partner", "target", "unk5", "unk6")


class GlowColour(OptionCounter):
    """
    A patch that allows modifying and randomizing
    the glow colour for the different objects in the
    game. A value of -1 will get a random value. max 65535
    Glowing happens in a gradient from white to the specified color in (likely) RGB555
    Player cyan by default
    Wild Pokémon red by default
    NPCs and Targets yellow-green

    -1: random
    0x0000 (0): black
    0x001F (31): red
    0x03F0 (1008): yellow-green
    0x7FE0 (32736): cyan
    0xFFFF (65535): white
    """

    min = -1
    max = 0xFFFF
    valid_keys = frozenset(GLOW_OPTIONS)
    default = {
        GLOW_OPTIONS[0]: 0x7FE0,
        GLOW_OPTIONS[1]: 0x001F,
        GLOW_OPTIONS[2]: 0x03F0,
        GLOW_OPTIONS[3]: 0x03F0,
        GLOW_OPTIONS[4]: 0x7FE0,
        GLOW_OPTIONS[5]: 0x7FE0,
        GLOW_OPTIONS[6]: 0x7FE0,
    }


class OptionalPatches(OptionSet):
    """
    This option allows removing roadblocks in the game
    that are not required to be removed, but may be preferred
    - Instant text
        Changes the text routine so that every line is printed
        instantly. Speeds up gameplay, removes a little characters of some scenes.
    - Skip School
        Will skip the entire school section.
        Shaves at least 40 minutes of dialogue and textboxes
        off your playthrough. Does not change logic, and has school
        checks stay in logic. You choose your partner upon new game.
        Randomized reduces the location count by a couple for early goals.
    - Out of logic surf Vien Forest
        In a randomized game, will allow accessing the west
        part of Vien Forest before mission 10 out of logic.
        Can be used to allow a little extra gameplay.
        If the goal does not equal or exceed mission 10, no
        unique mons are placed there.
    - Out of logic surf Almia Castle
        In a randomized game, will allow accessing all the way into
        Almia Castle before mission 10 out of logic.
        Is just painful. Don't do this.
        If the goal does not equal or exceed mission 10, no
        unique mons are placed there.
    - Protect the Ranger Union HQ!
        This will allow leaving the ranger HQ during
        mission 15 before completing it fully.
        Makes your life a little easier and prevents
        you from a soft softlock by being bad.
    - Earlier save spots Altru Building
        This moves the save spot on the outside to the right,
        allowing saving before fighting Magmortar.
        Only matters when playing with deathlink.
    - Early Staraptor
        Staraptor becomes available from the start of the game
    - National Dex order
        Sorts the browser in National Dex order. Is broken with sorting by name.
    """

    display_name = "Optional Patches"
    valid_keys = [
        "Instant text",
        "Skip School",
        "Out of logic surf Vien Forest",
        "Out of logic surf Almia Castle",
        "Protect the Ranger Union HQ!",
        "Earlier save spots Altru Building",
        "Early Staraptor",
        "National Dex order",
    ]

    default = [
        "Instant text",
        "Skip School",
        "Early Staraptor",
        "Protect the Ranger Union HQ!",
        # "National Dex order",
    ]


@dataclass
class PokemonRSOAOptions(PerGameCommonOptions):
    goals: Goals
    mission_clear_target: MissionClearTarget
    quest_clear_target: QuestClearTarget
    capture_percent_target: CapturePercentTarget
    # capture_rank_count_target: CaptureRankCountTarget
    # capture_rank_rank_target: CaptureRankRankTarget

    randomize_pokemon: RandomizePokemonEncounters
    randomize_pokemon_etc: RandomizePokemonEtc
    # randomize_target_field_move: RandomizeTargetFieldMove
    randomize_partners: RandomizePartners
    partner_starters: PartnerStarters
    partners: Partners
    blacklist_random_mons: BlacklistRandomMons

    death_link: PokemonRSOADeathLink
    death_link_damage: DeathlinkDamage

    level_up_item: LevelUpItem
    level_up_max: LevelUpItemMax
    level_up_percent: LevelUpItemPercent
    rank_up_item: RankUpItem
    styler_model_item: StylerModelItem
    field_move_item: FieldMoveItem

    capture_card_sanity: CaptureCardSanity
    partner_sanity: PartnerSanity

    trap_percentage: TrapsPercentage
    trap_distribution: TrapDistribution

    deferred_events: UniversalTrackerDeferredEvents

    auto_text_patch: AutoTextPatch
    glow_colour: GlowColour
    optional_patches: OptionalPatches

    def __init__(self, **kwargs):
        for f in fields(self):
            if f.name in kwargs:
                value = kwargs[f.name]
                if not isinstance(value, Option) and hasattr(f.type, "from_any"):
                    value = f.type.from_any(value)

                setattr(self, f.name, value)

    def get_rule_num(self):
        return self.mission_clear_target.value

    def get_skip_school(self):
        return "Skip School" in self.optional_patches.value

    def verify(self, world, player_name: str):
        errors = []
        if len(self.goals.value) == 0:
            errors.append(f"Player {player_name} has selected no goals")

        if len(self.partners.value) > (18 - len(self.partner_starters.value)):
            errors.append(
                f"{len(self.partner_starters.value)} starter partners have been specified. "
                f"A maximum of {18 - len(self.partner_starters.value)} can be set"
            )

        if GoalKeys.quest in self.goals.value:
            quests = sum(
                len(QUESTS_TABLE.get(i, []))
                for i in range(self.mission_clear_target.value + 1)
            )
            if quests < self.quest_clear_target:
                running = 0
                mission = 0
                while 41 > running < self.quest_clear_target and mission <= 17:
                    running += len(QUESTS_TABLE.get(mission, []))
                    mission += 1
                errors.append(
                    f"Player {player_name} has quest_clear for {self.quest_clear_target.value}, "
                    f"while mission {self.mission_clear_target.value} only supports {quests} quests."
                    f"Reduce quests or raise the mission to {mission}"
                )

            if (
                self.capture_card_sanity != CaptureCardSanity.option_sanity
                or self.partner_sanity != PartnerSanity.option_sanity
            ):
                errors.append(
                    f"Player {player_name} has quest_clear as one of its goals."
                    f"This requires both capture_card_sanity and partner_sanity to be set to sanity."
                )

        if len(errors) != 0:
            errors = [
                f"For option {getattr(self, 'display_name', self)} of player {player_name}:"
            ] + errors
            raise OptionError("\n".join(errors))

        if self.get_skip_school() and self.get_rule_num() == 0:
            self.optional_patches.value.remove("Skip School")
            logging.warning(
                f"Player {player_name} Set goal to school and skip school. School will not be skipped."
            )

        if self.trap_percentage > 0:
            for trap in ALL_TRAPS:
                if (
                    trap not in self.trap_distribution
                    or self.trap_distribution[trap] > 0
                ):
                    break
            else:
                self.trap_percentage.value = 0
                logging.warning(
                    f"Player {player_name} has set all trap distribution off. Turning traps off"
                )

        count = sum([self.auto_text_patch[op] != -1 for op in AUTO_TEXT_OPTIONS])
        if count not in [0, len(AUTO_TEXT_OPTIONS)]:
            for option in AUTO_TEXT_OPTIONS:
                if self.auto_text_patch[option] == -1:
                    self.auto_text_patch.value[option] = self.auto_text_patch.max
                    logging.warning(
                        f"Player {player_name}'s {option} has been defaulted to maximum"
                    )

        for key, value in self.glow_colour.value.items():
            if value == -1:
                self.glow_colour.value[key] = world.random.randint(0, GlowColour.max)


OPTION_GROUPS = [
    OptionGroup(
        "Goal options",
        [
            Goals,
            MissionClearTarget,
            QuestClearTarget,
            CapturePercentTarget,
            CaptureRankCountTarget,
            CaptureRankRankTarget,
        ],
    ),
    OptionGroup(
        "Pokemon Randomization options",
        [
            RandomizePokemonEncounters,
            RandomizePokemonEtc,
            RandomizePartners,
            PartnerStarters,
            Partners,
            BlacklistRandomMons,
        ],
    ),
    OptionGroup("Death link options", [PokemonRSOADeathLink, DeathlinkDamage]),
    OptionGroup(
        "Item options",
        [
            LevelUpItem,
            LevelUpItemMax,
            LevelUpItemPercent,
            RankUpItem,
            StylerModelItem,
            FieldMoveItem,
        ],
    ),
    OptionGroup("Sanity", [PartnerSanity, CaptureCardSanity]),
    OptionGroup("Traps", [TrapsPercentage, TrapDistribution]),
    OptionGroup(
        "Etc",
        [UniversalTrackerDeferredEvents],
    ),
    OptionGroup(
        "Optional patches",
        [AutoTextPatch, GlowColour, OptionalPatches],
    ),
]

# randomizer = {
#
# }
# PRESETS : Dict[str, Dict[str, Any]] = {
#     "randomizer": {}
# }
