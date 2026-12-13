from dataclasses import fields
from typing import TYPE_CHECKING, Any

from Options import Option
from .options import PokemonRSOAOptions

if TYPE_CHECKING:
    from .world import PokemonRSOA


def set_seed_and_ut(self: "PokemonRSOA"):
    ut_active = False
    # Check whether this is a fake generation performed by UT.
    if hasattr(self.multiworld, "re_gen_passthrough"):
        if self.game in self.multiworld.re_gen_passthrough:
            ut_active = True
            # Retrieve slot data from UT.
            re_gen_slot_data: dict[str, Any] = self.multiworld.re_gen_passthrough[
                self.game
            ]
            print("game", self.game)
            print("re_gen_slot data", re_gen_slot_data)
            # Populate options from slot data (for yaml-less tracking).
            # This goes through all of your options and replaces their (default due to yaml-less) values
            # with what was stored in slot data.
            for f in fields(PokemonRSOAOptions):
                opt: Option | None = getattr(self.options, f.name, None)
                if opt is not None:
                    key = re_gen_slot_data.get(f.name, None)
                    if key is None:
                        continue
                    print(key, f.name)
                    setattr(
                        self.options, f.name, opt.from_any(re_gen_slot_data[f.name])
                    )
            # Get the seed from slot data.
            self.seed = re_gen_slot_data["seed"]

    if not ut_active:
        # Real generation, so instead generate a seed.
        self.seed = self.random.getrandbits(64)

    # "Restart" this world's RNG using the seed that was either generated in a real world
    # or loaded from slot data (if this a UT re-generation).
    # This will make the fake world generate exactly like how the actual world generated.
    self.random.seed(self.seed)
