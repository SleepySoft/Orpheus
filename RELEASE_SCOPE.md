# Initial public development snapshot

The first repository snapshot contains the general-purpose framework, generic component implementations, editor, runtime, compiler, documentation, and example recipe templates. Historical application projects, workspace data, archived model-specific tools, and private compatibility extensions are not distributed here.

The optional `gain_ramper` and `iir_bank` components are not included in this snapshot. Recipes and tests which require them will need separate adaptation or authorization before they can be used. Example audio, screenshots, and saved tuning assets are not shipped; supply your own authorized input files for file-based examples. The current component catalog reflects the components actually included.

## Validation scope

- MSVC / Ninja default CMake configure and generate: passed.
- Independent build of `orpheus_olink` and `orpheus_builtin_scalar_math`: passed.
- Focused Python regression (local adapter, compiler macros, platform resolution and nodes, static timing, tuning package): 46 passed.
- Complete Windows/POSIX, UI and example-recipe acceptance testing: pending. The full historical test suite may reference optional features or example assets not included in this snapshot.

## Licensing

The project-wide release license is not yet selected. Public visibility does not grant additional rights to use, copy or redistribute this project. Third-party materials retain their original notices and applicable licenses.
