// @vitest-environment jsdom
// Mutation-audit gap tests for the secret input (lane L10-SECURITY), Track-Item: AUDIT-MUT-2.
import { describe, expect, it, vi } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import { FormProvider, useForm } from "react-hook-form";
import { CREATE_SOURCE_DEFAULTS } from "../create/createSourceHelpers";
import { AdvancedConfigFields } from "./AdvancedConfigFields";

vi.mock("@/services/knowledgeApi", () => ({
  getAdvancedConfigSchema: () =>
    Promise.resolve([
      {
        key: "pinecone_api_key",
        label: "API key",
        type: "text",
        secret: true,
        default: "",
      },
    ]),
}));

let latest: () => Record<string, unknown> = () => ({});

function Harness({ initial }: { initial?: string }) {
  const form = useForm({
    defaultValues:
      initial === undefined
        ? CREATE_SOURCE_DEFAULTS
        : {
            ...CREATE_SOURCE_DEFAULTS,
            advanced_config: { pinecone_api_key: initial },
          },
  });
  latest = () => form.getValues("advanced_config") as Record<string, unknown>;
  return (
    <FormProvider {...form}>
      <AdvancedConfigFields knowledgeType="pinecone" />
    </FormProvider>
  );
}

describe("AdvancedConfigFields secret input", () => {
  it("writes what is typed into an unsaved secret to the form, edit after edit", async () => {
    render(<Harness />);
    const input = (await screen.findByLabelText("API key")) as HTMLInputElement;
    expect(input.placeholder).not.toMatch(/saved/i);
    fireEvent.change(input, { target: { value: "abc" } });
    expect(latest().pinecone_api_key).toBe("abc");
    expect(input.value).toBe("abc");
    fireEvent.change(input, { target: { value: "abcd" } });
    expect(latest().pinecone_api_key).toBe("abcd");
  });

  it("after typing over a saved secret, shows the new text and keeps accepting edits", async () => {
    render(<Harness initial="********" />);
    const input = (await screen.findByLabelText("API key")) as HTMLInputElement;
    expect(input.placeholder).toMatch(/saved/i);
    fireEvent.change(input, { target: { value: "k1" } });
    expect(input.value).toBe("k1");
    expect(input.placeholder).not.toMatch(/saved/i);
    fireEvent.change(input, { target: { value: "k12" } });
    expect(latest().pinecone_api_key).toBe("k12");
  });

  it("treats only the exact server placeholder as a saved secret", async () => {
    render(<Harness initial="my-real-key" />);
    const input = (await screen.findByLabelText("API key")) as HTMLInputElement;
    expect(input.value).toBe("my-real-key");
    expect(input.placeholder).not.toMatch(/saved/i);
  });

  it("keeps autocomplete off so browsers do not fill a stored password", async () => {
    render(<Harness />);
    const input = (await screen.findByLabelText("API key")) as HTMLInputElement;
    expect(input.autocomplete).toBe("new-password");
  });
});
