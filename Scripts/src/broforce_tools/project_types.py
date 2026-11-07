"""Project type definitions for broforce-tools."""

# Anchors that are patterns rather than literal text; templates.py knows how to find each
GUIDS_ANCHOR = "<ProjectGuid> or SolutionGuid"
UMM_REFERENCE_ANCHOR = '<Reference Include="UnityModManager"> line'

# What ThunderstorePackage/README.md must hold for `bt init-thunderstore`
README_ANCHORS = ["PROJECT_NAME", "DESCRIPTION_PLACEHOLDER", "FEATURES_PLACEHOLDER", "WEBSITE_URL"]

# anchors: what a type's template must hold for `bt create`, matched across the type's file_patterns.
# rocketlib_anchors are also required with --with-rocketlib.
PROJECT_TYPES = {
    "mod": {
        "display_name": "Mod",
        "template_dir_name": "Mod Template",
        "class_prefix": "ModTemplate",
        "metadata_patterns": ["Info.json"],
        "version_file_label": "Info.json",
        "file_patterns": ["*.csproj", "*.cs", "*.sln", "*.json", "*.xml"],
        "install_subdir": "Mods",
        "has_code": True,
        "extra_dependencies": [],
        "anchors": ["Mod Template", "Mod_Template", "AUTHOR_NAME", GUIDS_ANCHOR],
        "rocketlib_anchors": [UMM_REFERENCE_ANCHOR],
        "min_library_versions": {"RocketLib": "2.4.3"},
    },
    "bro": {
        "display_name": "Bro",
        "template_dir_name": "Bro Template",
        "class_prefix": "BroTemplate",
        "metadata_patterns": ["*.mod.json"],
        "version_file_label": ".mod.json",
        "file_patterns": ["*.csproj", "*.cs", "*.sln", "*.json"],
        "install_subdir": "BroMaker_Storage",
        "has_code": True,
        "extra_dependencies": [],
        "anchors": ["Bro Template", "Bro_Template", "BroTemplate", "AUTHOR_NAME", "BROMAKER_VERSION", GUIDS_ANCHOR],
        "rocketlib_anchors": [UMM_REFERENCE_ANCHOR],
        "min_library_versions": {"BroMakerLib": "2.6.2", "RocketLib": "2.4.3"},
    },
    "wardrobe": {
        "display_name": "Wardrobe",
        "template_dir_name": "Wardrobe Template",
        "class_prefix": "WardrobeTemplate",
        "metadata_patterns": ["*.fa.json", "*.ac.json"],
        "version_file_label": None,
        "file_patterns": ["*.json"],
        "install_subdir": "DM_Wardrobes",
        "has_code": False,
        "extra_dependencies": ["DresserMod"],
        "anchors": ["Wardrobe Template"],
        "rocketlib_anchors": [],
        "placeholder_files": ["placeholder.png"],
    },
    "json-bro": {
        "display_name": "JSON Bro",
        "template_dir_name": "JSON Bro Template",
        "class_prefix": "JSONBroTemplate",
        "metadata_patterns": ["*.mod.json"],
        "version_file_label": ".mod.json",
        "file_patterns": ["*.json"],
        "install_subdir": "BroMaker_Storage",
        "has_code": False,
        "extra_dependencies": ["BroMaker"],
        "anchors": ["JSON Bro Template", "JSONBroTemplate", "AUTHOR_NAME", "BROMAKER_VERSION"],
        "rocketlib_anchors": [],
        "placeholder_files": ["sprite.png", "gunSprite.png", "special.png", "avatar.png", "cutscene.png"],
    },
}

# Types whose metadata declares the BroMaker version the mod was made for
DECLARES_BROMAKER_VERSION = ("bro", "json-bro")


def get_type_names() -> list[str]:
    return list(PROJECT_TYPES.keys())


def get_all_metadata_patterns() -> list[str]:
    patterns = []
    for t in PROJECT_TYPES.values():
        patterns.extend(t["metadata_patterns"])
    return patterns


def get_required_anchors(type_info: dict, with_rocketlib: bool) -> list[str]:
    anchors = list(type_info["anchors"])
    if with_rocketlib and type_info["has_code"]:
        anchors.extend(type_info["rocketlib_anchors"])
    return anchors
