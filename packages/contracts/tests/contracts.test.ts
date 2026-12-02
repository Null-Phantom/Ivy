import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import Ajv2020, { type AnySchema } from "ajv/dist/2020";
import addFormats from "ajv-formats";
import { describe, expect, it } from "vitest";
import {
  AppEventEnvelopeSchema,
  ApprovalDecisionSchema,
  ApprovalRequestSchema,
  AudioDeviceInfoSchema,
  CreateTaskRequestSchema,
  IvyErrorSchema,
  MemoryEntrySchema,
  MemorySettingsSchema,
  PermissionSnapshotSchema,
  RuntimeCapabilitiesSchema,
  RuntimeHealthSchema,
  ScreenCaptureFrameSchema,
  TaskSchema,
  ToolCallSchema,
  ToolResultSchema,
  ToolSpecSummarySchema,
  UiElementNodeSchema,
  VoiceLipSyncFrameSchema,
  VoiceMetricsSchema,
  VoiceSessionSchema,
  VoiceTranscriptSchema,
  WindowInfoSchema,
} from "../generated/ts/index.js";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const contractsDir = path.resolve(__dirname, "..");
const repoRoot = path.resolve(contractsDir, "../..");

const validFixtures = JSON.parse(
  fs.readFileSync(path.join(repoRoot, "tests/fixtures/contracts/valid_samples.json"), "utf8"),
) as Record<string, unknown[]>;

const invalidFixtures = JSON.parse(
  fs.readFileSync(path.join(repoRoot, "tests/fixtures/contracts/invalid_samples.json"), "utf8"),
) as Record<string, Array<{ case: string; payload: unknown }>>;

const zodSchemas = {
  Task: TaskSchema,
  CreateTaskRequest: CreateTaskRequestSchema,
  ToolCall: ToolCallSchema,
  ToolResult: ToolResultSchema,
  PermissionSnapshot: PermissionSnapshotSchema,
  ApprovalRequest: ApprovalRequestSchema,
  ApprovalDecision: ApprovalDecisionSchema,
  AudioDeviceInfo: AudioDeviceInfoSchema,
  VoiceLipSyncFrame: VoiceLipSyncFrameSchema,
  VoiceMetrics: VoiceMetricsSchema,
  VoiceSession: VoiceSessionSchema,
  VoiceTranscript: VoiceTranscriptSchema,
  IvyError: IvyErrorSchema,
  AppEventEnvelope: AppEventEnvelopeSchema,
  RuntimeHealth: RuntimeHealthSchema,
  RuntimeCapabilities: RuntimeCapabilitiesSchema,
  WindowInfo: WindowInfoSchema,
  UiElementNode: UiElementNodeSchema,
  ScreenCaptureFrame: ScreenCaptureFrameSchema,
  ToolSpecSummary: ToolSpecSummarySchema,
  MemoryEntry: MemoryEntrySchema,
  MemorySettings: MemorySettingsSchema,
} as const;

const schemaUrls: Record<keyof typeof zodSchemas, string> = {
  Task: "https://ivy.local/contracts/v1/schemas/task.schema.json#/$defs/Task",
  CreateTaskRequest:
    "https://ivy.local/contracts/v1/schemas/task.schema.json#/$defs/CreateTaskRequest",
  ToolCall: "https://ivy.local/contracts/v1/schemas/tool-call.schema.json#/$defs/ToolCall",
  ToolResult: "https://ivy.local/contracts/v1/schemas/tool-result.schema.json#/$defs/ToolResult",
  PermissionSnapshot:
    "https://ivy.local/contracts/v1/schemas/permission.schema.json#/$defs/PermissionSnapshot",
  ApprovalRequest:
    "https://ivy.local/contracts/v1/schemas/approval.schema.json#/$defs/ApprovalRequest",
  ApprovalDecision:
    "https://ivy.local/contracts/v1/schemas/approval.schema.json#/$defs/ApprovalDecision",
  AudioDeviceInfo:
    "https://ivy.local/contracts/v1/schemas/voice-session.schema.json#/$defs/AudioDeviceInfo",
  VoiceLipSyncFrame:
    "https://ivy.local/contracts/v1/schemas/voice-session.schema.json#/$defs/VoiceLipSyncFrame",
  VoiceMetrics:
    "https://ivy.local/contracts/v1/schemas/voice-session.schema.json#/$defs/VoiceMetrics",
  VoiceSession:
    "https://ivy.local/contracts/v1/schemas/voice-session.schema.json#/$defs/VoiceSession",
  VoiceTranscript:
    "https://ivy.local/contracts/v1/schemas/voice-session.schema.json#/$defs/VoiceTranscript",
  IvyError: "https://ivy.local/contracts/v1/schemas/error.schema.json#/$defs/IvyError",
  AppEventEnvelope:
    "https://ivy.local/contracts/v1/events/app-event.schema.json#/$defs/AppEventEnvelope",
  RuntimeHealth: "https://ivy.local/contracts/v1/schemas/runtime.schema.json#/$defs/RuntimeHealth",
  RuntimeCapabilities:
    "https://ivy.local/contracts/v1/schemas/runtime.schema.json#/$defs/RuntimeCapabilities",
  WindowInfo: "https://ivy.local/contracts/v1/schemas/automation.schema.json#/$defs/WindowInfo",
  UiElementNode:
    "https://ivy.local/contracts/v1/schemas/automation.schema.json#/$defs/UiElementNode",
  ScreenCaptureFrame:
    "https://ivy.local/contracts/v1/schemas/automation.schema.json#/$defs/ScreenCaptureFrame",
  ToolSpecSummary:
    "https://ivy.local/contracts/v1/schemas/automation.schema.json#/$defs/ToolSpecSummary",
  MemoryEntry: "https://ivy.local/contracts/v1/schemas/memory.schema.json#/$defs/MemoryEntry",
  MemorySettings: "https://ivy.local/contracts/v1/schemas/memory.schema.json#/$defs/MemorySettings",
};

function createAjvValidator(): Ajv2020 {
  const ajv = new Ajv2020({ strict: false, allErrors: true });
  addFormats(ajv);
  for (const folder of ["schemas", "events"]) {
    const dir = path.join(contractsDir, folder);
    for (const file of fs.readdirSync(dir)) {
      if (file.endsWith(".schema.json")) {
        const schema = JSON.parse(fs.readFileSync(path.join(dir, file), "utf8")) as AnySchema;
        ajv.addSchema(schema);
      }
    }
  }
  return ajv;
}

describe("Shared contracts (JSON Schema <-> Zod parity)", () => {
  const ajv = createAjvValidator();

  it("validates every valid fixture in both AJV and Zod", () => {
    for (const [contractName, samples] of Object.entries(validFixtures)) {
      const key = contractName as keyof typeof zodSchemas;
      const zodSchema = zodSchemas[key];
      const ajvValidate = ajv.getSchema(schemaUrls[key]);
      expect(zodSchema, `Missing Zod schema for ${contractName}`).toBeDefined();
      expect(ajvValidate, `Missing AJV schema for ${contractName}`).toBeDefined();

      for (const sample of samples) {
        expect(ajvValidate!(sample), `AJV failed for ${contractName}`).toBe(true);
        const parsed = zodSchema.safeParse(sample);
        expect(parsed.success, `Zod failed for ${contractName}`).toBe(true);
      }
    }
  });

  it("rejects every invalid fixture in both AJV and Zod", () => {
    for (const [contractName, cases] of Object.entries(invalidFixtures)) {
      const key = contractName as keyof typeof zodSchemas;
      const zodSchema = zodSchemas[key];
      const ajvValidate = ajv.getSchema(schemaUrls[key]);
      expect(zodSchema).toBeDefined();
      expect(ajvValidate).toBeDefined();

      for (const testCase of cases) {
        expect(
          ajvValidate!(testCase.payload),
          `AJV unexpectedly accepted ${contractName}:${testCase.case}`,
        ).toBe(false);
        const parsed = zodSchema.safeParse(testCase.payload);
        expect(parsed.success, `Zod unexpectedly accepted ${contractName}:${testCase.case}`).toBe(
          false,
        );
      }
    }
  });
});
