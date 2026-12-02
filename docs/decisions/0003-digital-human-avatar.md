# ADR 0003: Realistic 3D Digital Human Avatar & Lip-Sync Architecture

- **Status**: Accepted (Phase 4)
- **Date**: 2026-12-01

## Context

Ivy requires a realistic adult digital human avatar (female by default, male alternative) rendered natively inside the React + Tauri desktop application, responding naturally across `idle`, `listening`, `thinking`, `speaking`, `interrupted`, and `completed` states without cartoon aesthetics, unauthorized human likenesses, or ungrounded random mouth animation.

## Decision

### 1. MIT-Licensed Digital Human GLB Assets (`VALID`)

- Evaluated commercial licensing and redistribution constraints across avatar ecosystems:
  - _Ready Player Me_: public platform shut down on January 31, 2026, and example assets such as `brunette.glb` carried `CC BY-NC 4.0` non-commercial restrictions.
  - _Avaturn_ / _AvatarSDK_ / _VRoid Studio_ sample bundles: marked non-commercial without separate commercial enterprise licensing.
  - _Three.js `facecap.glb`_: sample third-party asset from Bannaflak intended for demos without explicit commercial redistribution clearance.
- Selected **`c-frame/valid-avatars-glb`** (`White_F_1_Busi.glb` default female, `2.0 MB`; `White_M_1_Busi.glb` male alternative, `1.7 MB`), derived from the **UCF & Google VALID library** under the permissive **MIT License** (`assets/avatars/MIT-LICENSE.txt`).
- Assets ship locally under `apps/desktop/public/avatars/` (zero runtime CDN dependency), use WebP-compressed normal/color textures, and expose `65` facial expression/viseme morph targets on `H_DDS_HighRes` plus `31` synchronized jaw/teeth morph targets on `h_TeethDown`.

### 2. Three.js & React Three Fiber 9 Architecture

- Built on `three`, `@react-three/fiber@^9`, and `@react-three/drei@^10` matching React 19.
- `AvatarContainer` lazy-loads `DigitalHumanStage` via `React.lazy` only when `avatarVisible === true` and WebGL2/WebGL is supported; JS bundle code-splitting avoids slowing non-3D screens.
- Offline procedural `<Environment>` with `<Lightformer>` panels eliminates any external HDR network calls.
- Outstretched T-pose upper-arm bones (`LeftArm`, `RightArm`) are relaxed programmatically in world space on mount, and the portrait camera (`fov = 32`) frames directly off measured `Head` and `HeadEnd` world bone positions.
- An `AvatarErrorBoundary` and `supportsWebGL()` guard provide an immediate fallback presence visual if GPU initialization fails or is disabled (e.g., headless CI or broken graphics drivers).

### 3. Audio-Synchronized Visemes & Expression State Machine

- Replaced random mouth oscillation with deterministic, dual-clock audio lip-sync:
  1. Python runtime (`ivy/voice/visemes.py`) translates English, Hinglish, and Devanagari Hindi text deterministically into articulation visemes (`VisemeId`) aligned to each streamed TTS chunk duration and normalized PCM16 RMS loudness (`VoiceLipSyncEvent` / `VoiceLipSyncFrame`).
  2. Rust `AudioPipelineBridge` (`apps/desktop/src-tauri/src/audio/mod.rs`) samples the actual hardware `cpal` speaker drain buffer RMS energy (`ivy://avatar-audio-level`) only during non-zero playback, zeroing immediately on `flush_playback()`.
  3. Interruption snaps active lip-sync weights closed (`speed = 28`), shows brief attentive awareness (`interrupted`), and transitions cleanly to `listening`.
  4. Natural speech or task completion triggers a warm positive `completed` expression (~`2.2 s`) before settling calmly into `idle`.

### 4. Performance Controls & Telemetry

- Supports `low` (`dpr: [1, 1]`, `30 FPS` cap, `powerPreference: "low-power"`), `balanced` (`dpr: [1, 1.5]`), and `high` (`dpr: [1, 2]`, shadows enabled) quality presets, compact/standard/expanded stage sizes, visibility hide toggle, and `reducedMotion` (`frameloop="demand"` while idle to eliminate continuous GPU draw cycles).
- Reports live `gl.info` geometry/texture/triangle counts, FPS, and JS heap memory (where exposed) inside **Settings -> Avatar**.

## Known Animation & Measurement Limitations

1. **Acoustic Viseme Timing Heuristic**: When using basic PCM16 streaming TTS providers without server-emitted word/phoneme timestamps, visemes are apportioned uniformly across each audio chunk window modulated by true audio RMS energy rather than word-level forced alignment. Switching to word/phoneme-timestamped providers can feed exact offsets directly into `VoiceVisemeCue` without changing avatar code.
2. **Hardware GPU Profiling**: WebGL FPS and Metal/DirectX memory usage metrics depend on real desktop GPU drivers on target macOS and Windows machines; automated Vitest CI tests run under JSDOM without hardware GPU acceleration (`supportsWebGL() === false`), exercising the animation pose/viseme solver, GLB morph-target parity, visibility/size controls, and fallback state deterministically.
