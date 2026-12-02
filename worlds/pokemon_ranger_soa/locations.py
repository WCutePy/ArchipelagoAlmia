from __future__ import annotations

from typing import TYPE_CHECKING, Dict, Set, Optional, List

from BaseClasses import ItemClassification, Location, Region
from .MonSelect import MonSelect
from .data import (
    data,
    LocationCategory,
    FieldMove,
    Party,
    QUESTS_TABLE,
)
from .items import PokemonRSOAItem
from .options import RandomizePokemonEncounters, PartnerSanity, CaptureCardSanity
from .randomize import apply_randomized_pokemon

if TYPE_CHECKING:
    from .world import PokemonRSOA


class PokemonRSOALocation(Location):
    game = "Pokemon Ranger Shadows of Almia"


def create_event_location(
    world: PokemonRSOA,
    event_loc_name: str,
    event_region: Region,
    event_item_name: Optional[str] = None,
    show_spoiler: bool = True,  # todo switch
    place_locked: bool = True,
) -> PokemonRSOALocation:
    if event_item_name is None:
        event_item_name = event_loc_name
    event_location = PokemonRSOALocation(
        world.player, event_loc_name, None, event_region
    )
    event_region.locations.append(event_location)

    if not show_spoiler:
        event_location.show_in_spoiler = False

    if not place_locked:
        return event_location

    event_location.place_locked_item(
        PokemonRSOAItem(
            event_item_name,
            ItemClassification.progression_skip_balancing,
            None,
            world.player,
        )
    )
    return event_location


def location_to_ap_id(location: data.LocationData) -> int:
    return location.id


def ap_id_to_location(id) -> data.LocationData:
    return next(location for location in data.locations.values() if location.id == id)


def create_location_label_to_id_map() -> Dict[str, int]:
    """
    Creates a map from location labels to their AP location id (address)
    """
    label_to_id_map: Dict[str, int] = {}

    for name, location_data in data.locations.items():
        label_to_id_map[location_data.label] = location_to_ap_id(location_data)

    return label_to_id_map


def get_location_names_with_ids(location_labels: list[str]) -> dict[str, int | None]:
    location_label_to_id_map = create_location_label_to_id_map()
    return {label: location_label_to_id_map[label] for label in location_labels}


def create_all_locations(
    world: PokemonRSOA,
    regions: Dict[str, Region],
) -> None:

    create_pokemon_locations(world, regions)

    default_region = regions.get("Overworld")

    locations_categories = [
        LocationCategory.MISSION,
        LocationCategory.QUEST,
    ]

    max_mission = world.options.mission_clear_target.value
    permitted_quests = []

    partner_quests = [35, 45, 36, 37, 44, 39, 38, 40]

    for i in range(0, max_mission + 1):
        for j in QUESTS_TABLE.get(i, []):
            if (
                j in partner_quests
                and world.options.partner_sanity == PartnerSanity.option_sanity
            ):
                permitted_quests.append(j)
            elif (
                j not in partner_quests
                and world.options.capture_card_sanity == CaptureCardSanity.option_sanity
            ):
                permitted_quests.append(j)

    for name, location_data in data.locations.items():
        if location_data.category not in locations_categories:
            continue

        if location_data.category == LocationCategory.MISSION:
            if int(name.strip("MISSION_")) > max_mission:
                continue
        elif location_data.category == LocationCategory.QUEST:
            if int(name.strip("QUEST_")) not in permitted_quests:
                continue

        if location_data.parent_region is None:
            region = default_region
        else:
            region = regions[location_data.parent_region]

        new_location = PokemonRSOALocation(
            world.player,
            location_data.label,
            world.location_name_to_id[location_data.label],
            region,
        )

        region.locations.append(new_location)

        if location_data.category in [LocationCategory.MISSION, LocationCategory.QUEST]:
            create_event_location(world, f"COMPLETE_{name}", region, show_spoiler=True)

    if (
        world.options.field_move_item != world.options.field_move_item.option_vanilla
        and world.get_rule_num() >= 13
    ):
        region = regions.get("m030_001")

        extra_location = PokemonRSOALocation(
            world.player,
            "Reach Oil Field Hideout",
            world.location_name_to_id["Reach Oil Field Hideout"],
            region,
        )
        extra_location.place_locked_item(world.create_item("Fly Unlock"))
        region.locations.append(extra_location)


def create_pokemon_locations(
    world: PokemonRSOA,
    regions: Dict[str, Region],
) -> None:

    region = Region("Browser", world.player, world.multiworld)
    regions[region.name] = region
    regions["Overworld"].connect(region, "Browser")

    full_map = MonSelect.get_rules_scope(world, world.options)
    if world.options.randomize_pokemon == RandomizePokemonEncounters.option_vanilla:

        for pokemon_id in world.capture_groups.get_ids_all:
            pokemon = data.species[pokemon_id]
            location_name = pokemon.location_capture_name
            new_location = PokemonRSOALocation(
                world.player,
                location_name,
                world.location_name_to_id[location_name],
                region,
            )
            region.locations.append(new_location)

        field_move_region = regions["Overworld"]
        add_field_move_events(
            world, world.capture_groups.get_ids_default, field_move_region
        )
        add_field_move_events(
            world,
            world.capture_groups.get_ids_ocean,
            field_move_region,
            party=Party.OCEAN,
        )
        return

    missable_mons = len(world.capture_groups.missable)
    browser_mons = len(world.capture_groups.browser)
    capture_mons = len(world.capture_groups.capture)
    capture_ocean_mons = len(world.capture_groups.capture_ocean)

    available_pool = [
        i for i in [*range(1, 271)] if i not in world.blacklisted_captures
    ]

    normal_include = []

    # maybe move these properly to randomize or some :skull:
    ocean_captures = []

    #  TODO ensure uniqueness in location count.
    one_options = [
        i for i in available_pool if i not in world.capture_groups.get_ids_all
    ]
    one_count = min(len(one_options), capture_mons - len(normal_include))
    one_each = world.random.sample(one_options, one_count)

    one_each = normal_include + one_each

    dupe_captures = world.random.choices(available_pool, k=capture_mons - len(one_each))
    captures = one_each + dupe_captures

    ocean_captures += world.random.choices(
        available_pool, k=capture_ocean_mons - len(ocean_captures)
    )

    if world.options.randomize_pokemon in [
        RandomizePokemonEncounters.option_mostly_bidoof,
    ]:
        captures = len(captures) * [4]
        ocean_captures = len(ocean_captures) * [4]

    world.random.shuffle(captures)
    for i in captures:
        if isinstance(i, list):
            i, form = i
            mon = data.species[i]
        else:
            mon = data.species[i]
            choices = list(mon.forms.keys())
            if len(choices) == 1:
                form = choices[0]
            else:
                form = world.random.choice(choices)

        new_item = PokemonRSOAItem(
            mon.event_can_capture(form=form),
            ItemClassification.progression_skip_balancing,
            None,
            world.player,
        )
        world.capture_groups.capture.append(new_item)
        world.capture_groups.default_ids_used.add(i)

    world.random.shuffle(ocean_captures)
    for i in ocean_captures:
        mon = data.species[i]
        choices = list(mon.forms.keys())
        if len(choices) == 1:
            form = choices[0]
        else:
            form = world.random.choice(choices)
        new_item = PokemonRSOAItem(
            mon.event_can_capture(Party.OCEAN, form=form),
            ItemClassification.progression_skip_balancing,
            None,
            world.player,
        )
        world.capture_groups.capture_ocean.append(new_item)
        world.capture_groups.ocean_ids_used.add(i)

    # TODO ensure all necessary field moves are inside the capture list *first*

    for i in world.capture_groups.get_ids_all:
        mon = data.species[i]

        location_name = mon.location_capture_name
        new_location = PokemonRSOALocation(
            world.player,
            location_name,
            world.location_name_to_id[location_name],
            region,
        )
        region.locations.append(new_location)

    field_move_region = regions["Overworld"]
    add_field_move_events(
        world,
        world.capture_groups.get_ids_default,
        field_move_region,
        party=Party.DEFAULT,
    )
    add_field_move_events(
        world, world.capture_groups.get_ids_ocean, field_move_region, party=Party.OCEAN
    )

    missable_options = [
        i
        for i in world.capture_groups.get_ids_all
        if i not in world.blacklisted_captures
    ]
    missable_items = world.random.choices(missable_options, k=missable_mons)
    if (
        world.options.randomize_pokemon
        == RandomizePokemonEncounters.option_mostly_bidoof
    ):
        missable_items = [4] * len(missable_items)

    for i in missable_items:
        mon = data.species[i]
        choices = list(mon.forms.keys())
        if len(choices) == 1:
            form = choices[0]
        else:
            form = world.random.choice(choices)
        new_item = PokemonRSOAItem(
            mon.event_missable(form=form),
            ItemClassification.filler,
            None,
            world.player,
        )
        world.capture_groups.missable.append(new_item)

    apply_randomized_pokemon(world)


def add_field_move_events(world, pool, region, party: Party = Party.DEFAULT):
    field_moves: Set[FieldMove] = set()

    for i in pool:
        pokemon = data.species[i]
        start_level = pokemon.field_move.level

        for j in range(1, start_level + 1):
            field_move = FieldMove(category=pokemon.field_move.category, level=j)
            field_moves.add(field_move)

    field_moves: List[FieldMove] = sorted(field_moves)
    for field_move in field_moves:
        create_event_location(
            world,
            field_move.event_can_use_field_move_party(party),
            region,
            place_locked=True,
        )
