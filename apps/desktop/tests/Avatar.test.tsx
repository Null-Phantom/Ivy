import fs from "node:fs";
import path from "node:path";
import { TooltipProvider } from "@ivy/ui";
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { AvatarContainer } from "../src/components/AvatarContainer.js";
import { AVATAR_ASSETS } from "../src/features/avatar/avatarConfig.js";
import {
  computeAvatarPose,
  createDeterministicTextCues,
  sampleLipSyncState,
  VISEME_TO_HEAD_MORPHS,
  VISEME_TO_TEETH_MORPHS,
  type ActiveLipSyncTimeline,
} from "../src/features/avatar/visemeMapper.js";

function readGlbMorphTargets(glbPath: string): Record<string, Set<string>> {
  const buf = fs.readFileSync(glbPath);
  const chunk0Length = buf.readUInt32LE(12);
  const jsonText = buf.subarray(20, 20 + chunk0Length).toString("utf8");
  const gltf = JSON.parse(jsonText) as {
    meshes?: Array<{ name?: string; extras?: { targetNames?: string[] } }>;
  };
  const result: Record<string, Set<string>> = {};
  for (const mesh of gltf.meshes ?? []) {
    if (mesh.name && mesh.extras?.targetNames) {
      result[mesh.name] = new Set(mesh.extras.targetNames);
    }
  }
  return result;
}

describe("3D Digital Human Avatar & Lip-Sync Architecture", () => {
  it("bundles MIT-licensed female and male GLB assets matching all mapped viseme morph targets", () => {
    const repoDesktopPublic = path.resolve(process.cwd(), "public");
    for (const gender of ["female", "male"] as const) {
      const glbPath = path.join(repoDesktopPublic, AVATAR_ASSETS[gender].url.replace(/^\//, ""));
      expect(fs.existsSync(glbPath), `Missing bundled avatar: ${glbPath}`).toBe(true);

      const morphSets = readGlbMorphTargets(glbPath);
      const headSet = morphSets.H_DDS_HighRes;
      const teethSet = morphSets.h_TeethDown;
      expect(headSet, `${gender} GLB missing H_DDS_HighRes`).toBeDefined();
      expect(teethSet, `${gender} GLB missing h_TeethDown`).toBeDefined();

      for (const mapping of Object.values(VISEME_TO_HEAD_MORPHS)) {
        for (const morphName of Object.keys(mapping)) {
          expect(headSet!.has(morphName), `${gender} missing head morph ${morphName}`).toBe(true);
        }
      }
      for (const mapping of Object.values(VISEME_TO_TEETH_MORPHS)) {
        for (const morphName of Object.keys(mapping)) {
          expect(teethSet!.has(morphName), `${gender} missing teeth morph ${morphName}`).toBe(true);
        }
      }
    }
  });

  it("drives deterministic audio-timed visemes and halts immediately on interruption or mute", () => {
    const timeline: ActiveLipSyncTimeline = {
      turnId: "turn_01",
      startedAtPerfMs: 1000,
      accumulatedMs: 240,
      rmsLevel: 0.8,
      isFinal: false,
      cues: [
        { startMs: 0, endMs: 120, viseme: "aa", intensity: 0.85 },
        { startMs: 120, endMs: 240, viseme: "mbp", intensity: 0.75 },
      ],
    };

    const sampleA = sampleLipSyncState({
      timeline,
      nowPerfMs: 1060,
      hardwareRms: 0.82,
      expression: "speaking",
      muted: false,
    });
    const sampleB = sampleLipSyncState({
      timeline,
      nowPerfMs: 1180,
      hardwareRms: 0.74,
      expression: "speaking",
      muted: false,
    });

    expect(sampleA.active).toBe(true);
    expect(sampleA.viseme).toBe("aa");
    expect(sampleA.headMorphs["h_expressions.AE_AA_h"]).toBeGreaterThan(0.2);
    expect(sampleB.viseme).toBe("mbp");
    expect(sampleB.headMorphs["h_expressions.MPB_Up_h"]).toBeGreaterThan(0.2);

    // Interruption and muting must silence all mouth shapes immediately.
    const interrupted = sampleLipSyncState({
      timeline,
      nowPerfMs: 1180,
      hardwareRms: 0.9,
      expression: "interrupted",
      muted: false,
    });
    expect(interrupted.active).toBe(false);
    expect(interrupted.headMorphs).toEqual({});

    const mutedSample = sampleLipSyncState({
      timeline,
      nowPerfMs: 1180,
      hardwareRms: 0.9,
      expression: "speaking",
      muted: true,
    });
    expect(mutedSample.active).toBe(false);
    expect(mutedSample.headMorphs).toEqual({});

    const previewCues = createDeterministicTextCues("Namaste Ivy");
    expect(previewCues.length).toBeGreaterThan(3);
  });

  it("computes distinct poses for idle, listening, thinking, speaking, interrupted, completed, and reducedMotion", () => {
    const base = {
      elapsedSec: 1.5,
      speechEnergy: 0.7,
      baselineSmile: 0.14,
      reducedMotion: false,
      idleBreathing: true,
      gazeTracking: true,
      pointerX: 0.5,
      pointerY: 0.25,
    };

    const idle = computeAvatarPose({ ...base, expression: "idle" });
    const listening = computeAvatarPose({ ...base, expression: "listening" });
    const thinking = computeAvatarPose({ ...base, expression: "thinking" });
    const speaking = computeAvatarPose({ ...base, expression: "speaking" });
    const interrupted = computeAvatarPose({ ...base, expression: "interrupted" });
    const completed = computeAvatarPose({ ...base, expression: "completed" });
    const reduced = computeAvatarPose({ ...base, expression: "idle", reducedMotion: true });

    expect(listening.browUp).toBeGreaterThan(idle.browUp);
    expect(thinking.browDown).toBeGreaterThan(0.1);
    expect(thinking.eyeYaw).toBeGreaterThan(0.1);
    expect(speaking.browUp).toBeGreaterThan(idle.browUp);
    expect(interrupted.browUp).toBeGreaterThan(0.2);
    expect(completed.smileClose).toBeGreaterThan(idle.smileClose);
    expect(reduced.spineBreathY).toBe(0);
    expect(reduced.eyeBlink).toBe(0);
  });

  it("renders fallback presence cleanly and supports visibility and size toggle controls", () => {
    let toggledHide = false;
    let cycledSize = false;

    const { rerender } = render(
      <TooltipProvider>
        <AvatarContainer
          state="idle"
          expression="idle"
          gender="female"
          quality="balanced"
          size="standard"
          visible={true}
          muted={false}
          reducedMotion={false}
          idleBreathing={true}
          gazeTracking={true}
          wakeWordEnabled={false}
          wakeWordPhrase="Hey Ivy"
          lipSyncTimeline={null}
          hardwarePlaybackRms={0}
          forceFallback={true}
          onToggleVisibility={() => {
            toggledHide = true;
          }}
          onCycleSize={() => {
            cycledSize = true;
          }}
        />
      </TooltipProvider>,
    );

    expect(screen.getByTestId("avatar-fallback-portrait")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Resize avatar (standard)" }));
    expect(cycledSize).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Hide 3D avatar" }));
    expect(toggledHide).toBe(true);

    rerender(
      <TooltipProvider>
        <AvatarContainer
          state="idle"
          expression="completed"
          gender="male"
          quality="low"
          size="compact"
          visible={false}
          muted={false}
          reducedMotion={true}
          idleBreathing={false}
          gazeTracking={false}
          wakeWordEnabled={false}
          wakeWordPhrase="Hey Ivy"
          lipSyncTimeline={null}
          hardwarePlaybackRms={0}
        />
      </TooltipProvider>,
    );
    expect(screen.getByTestId("avatar-hidden-state")).toBeInTheDocument();
    expect(screen.getByText("Completed")).toBeInTheDocument();
  });
});
