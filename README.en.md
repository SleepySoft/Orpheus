# Orpheus

> Initial release scope: this repository contains the general-purpose framework only. The `gain_ramper` and `iir_bank` optional components and dependent recipes require separate adaptation. Example audio and screenshots are not distributed; use your own authorized test assets for file-input recipes.

The project-wide release license is not yet selected; public visibility does not grant additional rights to use, copy or redistribute this project. Third-party dependencies retain their own notices and licenses.

English | [简体中文](README.md)

An intuitive, easily extensible audio processing framework based on visual programming, suitable for teaching and research, casual home use, and embeddable deployment.

## Why Orpheus

Orpheus started as a challenge to closed, costly visual audio modeling tools: a modern, free, open and intuitive tool that is enjoyable to use in daily listening as well as for serious DSP deployment. It is not a demo or a toy.

Key features:

- Debugging and simulation
- Professional audio components: basic audio processing controls, FIR/IIR, NLMS, FFT, power spectrum, …
- Per-platform code generation
- Contiguous memory design with zero dynamic allocation in the audio path
- Unified encoded parameter and resource IDs
- Tuning interfaces
- A modern web UI that is friendly to learning and everyday experimentation

### Modern UI

The web front end is soft and approachable instead of "industrial". Menus are at the top, status and logs at the bottom, components on the left and the parameter panel on the right; both side panels can collapse or expand.


### Learning-friendly

Every component has documentation, opened with the `</>` mark on its card. You can also browse the [built-in component index](components/orpheus/builtin/README.en.md) by purpose. Projects and nodes support notes for recording how a component is used in the current project. Built-in observation components make signal changes visible directly on the canvas.


### Fun to use

You can tune audio on Windows with your own effect model:

1. Install [VB-CABLE](https://vb-audio.com/Cable/).
2. Set your player output to `CABLE Input`.
3. In the "Audio capture" (`device_in`) component select `CABLE Input` as the capture device.
4. In "Device output" (`device_out`) select your headphones/speakers.

Orpheus then takes over the player's audio and applies your model.


### Industrial and AI-friendly

- Automatic C code generation
- Unified debug bridge for both dynamic runs and embedded devices
- Zero dynamic allocation in the framework and built-in components
- Contiguous memory layout and bulk transfer designed for tuning parameters
- Documentation organized as README + AGENTS + WHY/WHAT/HOW, plus a SKILL so agents can use the system without friction

## Documentation

The design and architecture documents (WHY / WHAT / HOW) are maintained in Chinese:

- [`docs/README.md`](docs/README.md) — WHY/WHAT/HOW navigation
- [`docs/WHY/00-index.md`](docs/WHY/00-index.md) — motivation, trade-offs and design principles
- [`docs/WHAT/00-index.md`](docs/WHAT/00-index.md) — product goals, requirements and scope
- [`docs/HOW/00-index.md`](docs/HOW/00-index.md) — architecture, mechanisms and roadmap
- [Compile macros](docs/HOW/reference/compile-macros.md), [data fragments](docs/HOW/reference/tuning-package.md), [continuous observation](docs/HOW/reference/offline-observation.md) — three independently usable foundations for reproducible experiments.

## Quick start (single-command mode)

### 0. Install the build toolchain

Building needs **CMake + Ninja + a C/C++ compiler**:

- **CMake**: https://cmake.org/download/ (enable "Add CMake to system PATH").
- **Ninja**: `winget install Ninja-build.Ninja` (or `pip install ninja`).
- **Compiler**, choose one:
  - **MinGW (recommended)**: install Strawberry Perl (bundles GCC): https://strawberryperl.com/ and add `C:\Strawberry\c\bin` to PATH. The old gcc 4.9.2 bundled with Perl is not usable; use Strawberry's version.
  - **MSVC**: Visual Studio 2022 Build Tools (select "Desktop development with C++"). Run `python -m orpheus_core.cli build` once from "x64 Native Tools Command Prompt for VS 2022"; afterwards `cli build` locates MSVC (`vcvars64.bat`) automatically.

Full verification uses **Python 3.12 + Node.js 20 + MSVC x64**:

```powershell
./scripts/verify.ps1 -Python C:\path\to\python.exe
```

```powershell
# 1. Install the Python package (with HTTP server dependencies)
pip install -e orpheus_core

# 2. Build components and runtime (needs cmake + ninja + compiler)
python -m orpheus_core.cli build

# 3. Build the UI static files once
cd ui; npm install; npm run build; cd ..

# 4. Start backend + web UI and open the browser
python serve.py --open        # or: python -m orpheus_core.cli serve --open
# → http://127.0.0.1:8000 serves both API (/api) and UI (/)
```

Component generation and building are two steps, but a fresh install does not need manual generation: built-in `generated/` sources are committed. If a build reports that generator output or component configuration changed, regenerate the affected component with `python .\scripts\generate_component.py .\components\orpheus\builtin\<name>\component.yaml` and rebuild.

For front-end development use `cd ui && npm start` (port 3000, proxies API to 8000).

```powershell
cd ui; npm run test:e2e       # Playwright: real backend + browser core flows
cd ..; python scripts/benchmark_graph.py --nodes 128 --blocks 1000
```

### UI workflow

Use the top-left project selector to open a project → drag components onto the canvas, connect and tune parameters (autosaved with 1.5 s debounce, or Ctrl+S) → check the graph → choose an execution implementation:

- **▶ Run** (dynamic Runtime): picks the execution trigger from the graph. Device graphs are paced by the sound-card callback; device-free graphs are actively advanced at full speed by default. Inputs and outputs combine freely: system audio → processing → WAV is recording; WAV → processing → sound card is playback.
- **⚙ Build & Run** (code generation path): generate a standalone C project → static build → run; outputs are tested byte-for-byte against the dynamic path.

"Real time" is not a third execution mode; it is the pacing setting of the active advancer. Local/serial in the toolbar is the access endpoint. See `docs/HOW/reference/execution-model.md` for the full model.

Generated projects compile the product graph into the `orpheus_graph` static library (`include/orpheus_graph.h`, `src/orpheus_graph.c`); `src/main.c` is a minimal integration example and `src/host_cli.c` / `orpheus_generated_cli` hold PC verification helpers. Portless "Access bridge" nodes are saved as top-level `bridges` (currently `uart + olink`; legacy `uart_link` migrates automatically).

"Download ZIP" exports the whole project directory.

**Device routing**: the `device_in` / `device_out` components let you pick devices (including virtual cables such as VB-Cable); the capture source can use "System sound (Loopback)" to intercept audio played by other applications.

**Scenario examples**: create projects from the learning series in [`examples/README.md`](examples/README.md) (Chinese). They cover tone/balance/volume/fade/mute, EQ presets, program leveling, frequency domain, adaptive filters, control links, reblocking, dual-Task hosts and deployment.

**Unified component packages**: select nodes → "Wrap as subcomponent" → boundary ports are generated and replaced with one instance node; double-click to edit the inner graph in its own tab. Source, binary and composite implementations are all referenced by component ID; project `imports` resolve definitions from any relative directory or the global library, and compilation expands recursively to atomic graphs (the Runtime is unaware of hierarchy).

**Component colors**: purple marks subgraph packages; blue-gray marks built-in/shared components and light green marks project/custom components.

**Auto layout**: ELK lays out nodes left-to-right by data dependency; trigger edges only help place nodes without data dependencies. Scalar history write-back edges are drawn as dashed lines from above and do not affect layering. Layout only saves coordinates of the current page.

**Portable module delivery**: `imports` can reference public definitions from another delivery directory with `{package: ../module, component: component-id}`; use `module-check` to validate public ports and internal data wiring.

Composite components can expose inner parameters/control points via `parameters[].maps_to/direction`; instance parameters override inner defaults and top-level control links map across recursive subgraphs. Multi-Task entries are supported; cross-Task audio uses the fixed-capacity SPSC ring buffer of `async_bridge`. Projects with `lesson` show a "Lesson" entry with structural checks.

**Debug bypass**: toggling "Debug bypass" (saved immediately) keeps fully isolated nodes and residual audio flows without a valid clock source in the canvas and `project.yaml` but excludes them from the execution plan; retained paths still get full validation. CLI equivalents: `python -m orpheus_core.cli compile <project.yaml> --debug` / `--strict`.

### Project layout and API

- Projects live in `workspace/<project>/` (gitignored); `project.yaml` stores the top-level graph and imports; composite/source/binary definitions and assets may live in any relative directory inside the project.
- Global library and project-private components share one component ID/manifest mechanism.
- Backend API: `GET/PUT /api/projects/{name}`, `POST .../compile`, `POST .../run`, `GET .../download`, `GET /api/components` (accepts `?lang=en` for localized component metadata), etc. See `orpheus_core/orpheus_core/server/app.py`.

## Languages

- The UI ships with a lightweight i18n framework under `ui/src/i18n/`. Each language is one self-describing JSON file in `ui/src/i18n/locales/` (e.g. `en-US.json`); add a new file there and `npm start` / `npm run build` / `npm test` picks it up automatically. Switch language in the top toolbar.
- Built-in component metadata is localized with `component.<lang>.yaml` sidecar files and docs with `README.<lang>.md` sidecar files inside each component directory, resolved by `lang` query parameter with fallback to the default Chinese files. `scripts/localize_component_docs.py --lang <lang>` regenerates the reference docs.