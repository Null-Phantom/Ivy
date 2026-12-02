import { Environment, Lightformer, useGLTF } from "@react-three/drei";
import { Canvas, useFrame, useThree } from "@react-three/fiber";
import { Suspense, useEffect, useMemo, useRef } from "react";
import * as THREE from "three";
import { clone as cloneSkinned } from "three/examples/jsm/utils/SkeletonUtils.js";
import type { VoiceGender } from "@ivy/contracts";
import type {
  AvatarExpressionState,
  AvatarQualityPreset,
  AvatarRenderMetrics,
} from "../../types/ui.js";
import { AVATAR_ASSETS, AVATAR_QUALITY_PROFILES } from "./avatarConfig.js";
import {
  computeAvatarPose,
  sampleLipSyncState,
  type ActiveLipSyncTimeline,
} from "./visemeMapper.js";

export interface DigitalHumanStageProps {
  gender: VoiceGender;
  expression: AvatarExpressionState;
  quality: AvatarQualityPreset;
  reducedMotion: boolean;
  idleBreathing: boolean;
  gazeTracking: boolean;
  muted: boolean;
  lipSyncTimeline: ActiveLipSyncTimeline | null;
  hardwarePlaybackRms: number;
  onReady?: () => void;
  onMetrics?: (metrics: AvatarRenderMetrics) => void;
}

interface AvatarRigRefs {
  headMesh: THREE.Mesh | null;
  teethMesh: THREE.Mesh | null;
  headBone: THREE.Object3D | null;
  neckBone: THREE.Object3D | null;
  spineBone: THREE.Object3D | null;
  leftEye: THREE.Object3D | null;
  rightEye: THREE.Object3D | null;
  restQuats: Map<string, THREE.Quaternion>;
  restPositions: Map<string, THREE.Vector3>;
}

const HEAD_EXPRESSION_KEYS = [
  "h_expressions.ReyeClose_h",
  "h_expressions.LeyeClose_h",
  "h_expressions.RsmileClose_h",
  "h_expressions.LsmileClose_h",
  "h_expressions.RsmileOpen_h",
  "h_expressions.LsmileOpen_h",
  "h_expressions.RbrowUp_h",
  "h_expressions.LbrowUp_h",
  "h_expressions.RRbrowUp_h",
  "h_expressions.LLbrowUp_h",
  "h_expressions.RbrowDown_h",
  "h_expressions.LbrowDown_h",
  "h_expressions.Rsquint_h",
  "h_expressions.Lsquint_h",
] as const;

const WORLD_X = new THREE.Vector3(1, 0, 0);
const WORLD_Y = new THREE.Vector3(0, 1, 0);
const WORLD_Z = new THREE.Vector3(0, 0, 1);

function relaxArmBone(armBone: THREE.Object3D | undefined, side: "left" | "right"): void {
  if (!armBone || armBone.children.length === 0) return;
  const child = armBone.children[0];
  if (!child) return;

  armBone.updateMatrixWorld(true);
  const pArm = new THREE.Vector3();
  const pChild = new THREE.Vector3();
  armBone.getWorldPosition(pArm);
  child.getWorldPosition(pChild);

  const currentDir = pChild.sub(pArm);
  if (currentDir.lengthSq() < 1e-6) return;
  currentDir.normalize();

  // Rotate horizontally outstretched T-pose arms down naturally (~78 deg) alongside torso.
  const desiredDir = new THREE.Vector3(side === "left" ? -0.18 : 0.18, -0.97, 0.12).normalize();
  const worldDelta = new THREE.Quaternion().setFromUnitVectors(currentDir, desiredDir);

  if (armBone.parent) {
    const parentWorldQuat = new THREE.Quaternion();
    armBone.parent.getWorldQuaternion(parentWorldQuat);
    const localDelta = parentWorldQuat
      .clone()
      .invert()
      .multiply(worldDelta)
      .multiply(parentWorldQuat);
    armBone.quaternion.premultiply(localDelta);
  }
}

function applyWorldDeltaRotation(
  bone: THREE.Object3D | null,
  restQuat: THREE.Quaternion | undefined,
  pitchRad: number,
  yawRad: number,
  rollRad: number,
  tmpEuler: THREE.Euler,
  tmpWorldDelta: THREE.Quaternion,
  tmpParentQuat: THREE.Quaternion,
): void {
  if (!bone || !restQuat) return;
  tmpEuler.set(pitchRad, yawRad, rollRad, "YXZ");
  tmpWorldDelta.setFromEuler(tmpEuler);

  if (bone.parent) {
    bone.parent.getWorldQuaternion(tmpParentQuat);
    const invParent = tmpParentQuat.clone().invert();
    bone.quaternion
      .copy(restQuat)
      .premultiply(invParent.multiply(tmpWorldDelta).multiply(tmpParentQuat));
  } else {
    bone.quaternion.copy(restQuat).premultiply(tmpWorldDelta);
  }
}

function lerpMorphTargets(
  mesh: THREE.Mesh | null,
  targetMap: Record<string, number>,
  lerpFactor: number,
): void {
  if (!mesh || !mesh.morphTargetDictionary || !mesh.morphTargetInfluences) return;
  const dict = mesh.morphTargetDictionary;
  const influences = mesh.morphTargetInfluences;

  for (let i = 0; i < influences.length; i++) {
    const current = influences[i] ?? 0;
    influences[i] = current + (0 - current) * lerpFactor;
  }

  for (const [name, targetWeight] of Object.entries(targetMap)) {
    const idx = dict[name];
    if (idx !== undefined && idx >= 0 && idx < influences.length) {
      const current = influences[idx] ?? 0;
      influences[idx] = current + (Math.max(0, Math.min(1, targetWeight)) - current) * lerpFactor;
    }
  }
}

function DigitalHumanActor({
  gender,
  expression,
  quality,
  reducedMotion,
  idleBreathing,
  gazeTracking,
  muted,
  lipSyncTimeline,
  hardwarePlaybackRms,
  onReady,
  onMetrics,
}: DigitalHumanStageProps) {
  const asset = AVATAR_ASSETS[gender];
  const gltf = useGLTF(asset.url);
  const { camera, gl, invalidate } = useThree();
  const rigRef = useRef<AvatarRigRefs>({
    headMesh: null,
    teethMesh: null,
    headBone: null,
    neckBone: null,
    spineBone: null,
    leftEye: null,
    rightEye: null,
    restQuats: new Map(),
    restPositions: new Map(),
  });

  const frameCounterRef = useRef({ frames: 0, lastReportMs: 0, elapsedSinceStep: 0 });
  const tempObjects = useMemo(
    () => ({
      euler: new THREE.Euler(),
      worldDelta: new THREE.Quaternion(),
      parentQuat: new THREE.Quaternion(),
    }),
    [],
  );

  // Rebind SkinnedMesh bones cleanly so cloned character skeletons animate independently.
  const clonedScene = useMemo(() => cloneSkinned(gltf.scene), [gltf.scene]);

  useEffect(() => {
    const bonesByName = new Map<string, THREE.Object3D>();
    let headMesh: THREE.Mesh | null = null;
    let teethMesh: THREE.Mesh | null = null;

    clonedScene.traverse((obj) => {
      bonesByName.set(obj.name, obj);
      if (obj instanceof THREE.Mesh) {
        obj.frustumCulled = false;
        obj.castShadow = quality === "high";
        obj.receiveShadow = quality === "high";
        if (obj.name === "H_DDS_HighRes") {
          headMesh = obj;
        } else if (obj.name === "h_TeethDown") {
          teethMesh = obj;
        }
        const mats = Array.isArray(obj.material) ? obj.material : [obj.material];
        for (const mat of mats) {
          if (mat instanceof THREE.MeshStandardMaterial) {
            mat.envMapIntensity = obj.name === "h_wig" ? 0.55 : 0.72;
            if (obj.name === "h_L_eye" || obj.name === "h_R_eye") {
              mat.roughness = 0.08;
              mat.metalness = 0.05;
            }
          }
        }
      }
    });

    // Relax outstretched T-pose arms down naturally before saving rest transforms.
    relaxArmBone(bonesByName.get("LeftArm"), "left");
    relaxArmBone(bonesByName.get("RightArm"), "right");

    clonedScene.updateMatrixWorld(true);

    const headBone = bonesByName.get("Head") ?? null;
    const headEndBone = bonesByName.get("HeadEnd") ?? null;
    const neckBone = bonesByName.get("Neck") ?? null;
    const spineBone = bonesByName.get("Spine2") ?? null;
    const leftEye = bonesByName.get("LeftEye") ?? null;
    const rightEye = bonesByName.get("RightEye") ?? null;

    const restQuats = new Map<string, THREE.Quaternion>();
    const restPositions = new Map<string, THREE.Vector3>();
    for (const [label, node] of [
      ["Head", headBone],
      ["Neck", neckBone],
      ["Spine2", spineBone],
      ["LeftEye", leftEye],
      ["RightEye", rightEye],
    ] as const) {
      if (node) {
        restQuats.set(label, node.quaternion.clone());
        restPositions.set(label, node.position.clone());
      }
    }

    rigRef.current = {
      headMesh,
      teethMesh,
      headBone,
      neckBone,
      spineBone,
      leftEye,
      rightEye,
      restQuats,
      restPositions,
    };

    // Frame portrait cleanly from upper chest to head crown based on exact world bone metrics.
    if (headBone) {
      const headPos = new THREE.Vector3();
      const headEndPos = new THREE.Vector3();
      headBone.getWorldPosition(headPos);
      if (headEndBone) {
        headEndBone.getWorldPosition(headEndPos);
      } else {
        headEndPos.copy(headPos).add(new THREE.Vector3(0, 0.19, 0));
      }
      const headSpan = Math.max(0.16, Math.abs(headEndPos.y - headPos.y));
      const lookY = headPos.y + headSpan * 0.24;
      const camZ = headPos.z + headSpan * 3.05;
      camera.position.set(headPos.x, lookY + headSpan * 0.08, camZ);
      camera.lookAt(headPos.x, lookY, headPos.z);
      camera.updateProjectionMatrix();
    }

    invalidate();
    onReady?.();
  }, [camera, clonedScene, invalidate, onReady, quality]);

  useFrame((state, delta) => {
    const rig = rigRef.current;
    const profile = AVATAR_QUALITY_PROFILES[quality];
    frameCounterRef.current.elapsedSinceStep += delta;
    if (profile.maxFps < 60 && frameCounterRef.current.elapsedSinceStep < 1 / profile.maxFps) {
      return;
    }
    const stepDt = Math.min(0.1, frameCounterRef.current.elapsedSinceStep);
    frameCounterRef.current.elapsedSinceStep = 0;

    const nowPerf = typeof performance !== "undefined" ? performance.now() : Date.now();
    const lip = sampleLipSyncState({
      timeline: lipSyncTimeline,
      nowPerfMs: nowPerf,
      hardwareRms: hardwarePlaybackRms,
      expression,
      muted,
    });

    const pose = computeAvatarPose({
      elapsedSec: state.clock.getElapsedTime(),
      expression,
      speechEnergy: lip.energy,
      baselineSmile: asset.baselineSmile,
      reducedMotion,
      idleBreathing,
      gazeTracking,
      pointerX: state.pointer.x,
      pointerY: state.pointer.y,
    });

    // Combine mouth visemes with facial expressions seamlessly.
    const headWeights: Record<string, number> = { ...lip.headMorphs };
    headWeights["h_expressions.ReyeClose_h"] = pose.eyeBlink;
    headWeights["h_expressions.LeyeClose_h"] = pose.eyeBlink;
    headWeights["h_expressions.RsmileClose_h"] = pose.smileClose;
    headWeights["h_expressions.LsmileClose_h"] = pose.smileClose;
    headWeights["h_expressions.RsmileOpen_h"] = pose.smileOpen;
    headWeights["h_expressions.LsmileOpen_h"] = pose.smileOpen;
    headWeights["h_expressions.RbrowUp_h"] = pose.browUp;
    headWeights["h_expressions.LbrowUp_h"] = pose.browUp;
    headWeights["h_expressions.RRbrowUp_h"] = pose.browUp * 0.7;
    headWeights["h_expressions.LLbrowUp_h"] = pose.browUp * 0.7;
    headWeights["h_expressions.RbrowDown_h"] = pose.browDown;
    headWeights["h_expressions.LbrowDown_h"] = pose.browDown;
    headWeights["h_expressions.Rsquint_h"] = pose.squint;
    headWeights["h_expressions.Lsquint_h"] = pose.squint;

    // Preserve explicit list of expression keys while snapping closed rapidly if interrupted.
    void HEAD_EXPRESSION_KEYS;
    const mouthSpeed = expression === "interrupted" || muted ? 28 : 16;
    const lerpFactor = Math.min(1, stepDt * mouthSpeed);

    lerpMorphTargets(rig.headMesh, headWeights, lerpFactor);
    lerpMorphTargets(rig.teethMesh, lip.teethMorphs, lerpFactor);

    // Apply subtle breathing on Spine2 position + natural Neck/Head/Eye bone motion.
    if (rig.spineBone) {
      const basePos = rig.restPositions.get("Spine2");
      if (basePos) {
        rig.spineBone.position.set(
          basePos.x,
          basePos.y + pose.spineBreathY * 100, // Spine2 local bone units are cm
          basePos.z,
        );
      }
    }

    const { euler, worldDelta, parentQuat } = tempObjects;
    applyWorldDeltaRotation(
      rig.neckBone,
      rig.restQuats.get("Neck"),
      pose.neckRotX,
      pose.headRotY * 0.35,
      0,
      euler,
      worldDelta,
      parentQuat,
    );
    applyWorldDeltaRotation(
      rig.headBone,
      rig.restQuats.get("Head"),
      pose.headRotX,
      pose.headRotY,
      pose.headRotZ,
      euler,
      worldDelta,
      parentQuat,
    );
    applyWorldDeltaRotation(
      rig.leftEye,
      rig.restQuats.get("LeftEye"),
      -pose.eyePitch,
      pose.eyeYaw,
      0,
      euler,
      worldDelta,
      parentQuat,
    );
    applyWorldDeltaRotation(
      rig.rightEye,
      rig.restQuats.get("RightEye"),
      -pose.eyePitch,
      pose.eyeYaw,
      0,
      euler,
      worldDelta,
      parentQuat,
    );

    // Sample GPU/memory metrics at 2-second cadence cleanly.
    frameCounterRef.current.frames += 1;
    if (frameCounterRef.current.lastReportMs === 0) {
      frameCounterRef.current.lastReportMs = nowPerf;
    } else if (nowPerf - frameCounterRef.current.lastReportMs >= 2000) {
      const elapsedS = (nowPerf - frameCounterRef.current.lastReportMs) / 1000;
      const fps = Math.round(frameCounterRef.current.frames / Math.max(0.1, elapsedS));
      frameCounterRef.current.frames = 0;
      frameCounterRef.current.lastReportMs = nowPerf;

      const perfWithMem = performance as Performance & {
        memory?: { usedJSHeapSize: number };
      };
      const jsHeapMb = perfWithMem.memory
        ? Math.round((perfWithMem.memory.usedJSHeapSize / (1024 * 1024)) * 10) / 10
        : null;

      onMetrics?.({
        fps,
        geometries: gl.info.memory.geometries,
        textures: gl.info.memory.textures,
        triangles: gl.info.render.triangles,
        jsHeapMb,
        quality,
      });
    }
  });

  // Unused world basis constants referenced to keep clean orientation docs explicit.
  void WORLD_X;
  void WORLD_Y;
  void WORLD_Z;

  return <primitive object={clonedScene} />;
}

export function DigitalHumanStage(props: DigitalHumanStageProps) {
  const profile = AVATAR_QUALITY_PROFILES[props.quality];
  const demandOnly = props.reducedMotion && props.expression === "idle";

  return (
    <Canvas
      dpr={profile.dpr}
      shadows={profile.shadows}
      frameloop={demandOnly ? "demand" : "always"}
      camera={{ fov: 32, near: 0.05, far: 25 }}
      gl={{
        antialias: profile.antialias,
        alpha: true,
        powerPreference: props.quality === "low" ? "low-power" : "high-performance",
        toneMapping: THREE.ACESFilmicToneMapping,
        toneMappingExposure: 1.04,
      }}
      className="h-full w-full"
    >
      {/* Calm studio 3-point lighting with subtle lavender rim matching Ivy's design tokens */}
      <ambientLight intensity={0.45} />
      <directionalLight position={[1.2, 2.2, 2.4]} intensity={1.45} color="#fff7ed" />
      <directionalLight position={[-1.4, 1.5, 1.4]} intensity={0.55} color="#dbeafe" />
      <directionalLight position={[0.0, 1.9, -1.8]} intensity={0.75} color="#a78bfa" />

      {/* Offline procedural Lightformers avoid any external HDR network fetch */}
      <Environment resolution={128} frames={1} environmentIntensity={profile.envIntensity}>
        <Lightformer form="rect" intensity={2.2} position={[0, 3, 2]} scale={[5, 3, 1]} />
        <Lightformer
          form="rect"
          intensity={1.1}
          color="#c4b5fd"
          position={[-3, 1.5, -1]}
          scale={[4, 3, 1]}
        />
        <Lightformer form="ring" intensity={0.9} color="#e2e8f0" position={[2, 1.2, 2]} scale={2} />
      </Environment>

      <Suspense fallback={null}>
        <DigitalHumanActor {...props} />
      </Suspense>
    </Canvas>
  );
}

export default DigitalHumanStage;
