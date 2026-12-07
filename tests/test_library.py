from boilerromm.romm.client import RommClient
from boilerromm.romm.library import Game, Library

ROM = {
    "id": 7, "name": "Pokémon Platinum Version", "platform_id": 3, "platform_display_name": "Nintendo DS",
    "platform_slug": "nds", "fs_name": "Platinum.nds",
    "metadatum": {
        "genres": ["Role-playing (RPG)", "Turn-based strategy (TBS)", "Adventure", "Strategy"],
        "companies": ["Game Freak", "Nintendo", "The Pokémon Company", "Creatures"],
        "publishers": ["Nintendo", "The Pokémon Company", "Pokémon USA"],
        "franchises": ["Pokémon"],
        "game_modes": ["Single player", "Multiplayer"],
    },
}


def test_each_listed_game_carries_what_the_store_filters_on():
    lib = Library()
    lib.games = {7: Game.from_rom(ROM, RommClient("https://romm.test"))}
    game = lib.snapshot(lambda _: "available")["games"][0]
    assert game["developers"] == ["Game Freak", "Nintendo", "The Pokémon Company"]
    assert game["publishers"] == ["Nintendo", "The Pokémon Company"]
    assert game["franchises"] == ["Pokémon"]
    assert game["game_modes"] == ["Single player", "Multiplayer"]


def test_a_game_without_metadata_lists_nothing():
    rom = {k: v for k, v in ROM.items() if k != "metadatum"}
    game = Game.from_rom(rom, RommClient("https://romm.test"))
    assert (game.developers, game.publishers, game.franchises, game.game_modes) == ([], [], [], [])
