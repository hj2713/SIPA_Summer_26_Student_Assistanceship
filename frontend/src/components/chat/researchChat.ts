import { createContext } from "react";
import type { AttachmentAdapter } from "@assistant-ui/react";
import { toast } from "sonner";
import type { Document } from "@/types/document";

export type ResearchDocument = Pick<Document, "id" | "filename" | "status">;

interface ResearchComposerState {
  documents: ResearchDocument[];
  pinnedDocuments: ResearchDocument[];
  setPinnedDocuments: React.Dispatch<React.SetStateAction<ResearchDocument[]>>;
  allowFailedDocuments?: boolean;
  documentHint?: string;
}

export const ResearchComposerContext = createContext<ResearchComposerState | null>(null);

const textFileTypes = ".txt,.md,.json,.js,.ts,.tsx,.jsx,.css,.html,.csv,.xml,.yml,.yaml,.ini,.conf,.log";

export const researchAttachments: AttachmentAdapter = {
  accept: textFileTypes,
  async add({ file }) {
    return {
      id: crypto.randomUUID(),
      name: file.name,
      type: "document",
      contentType: file.type,
      file,
      status: { type: "requires-action", reason: "composer-send" },
    };
  },
  async remove() {},
  async send(attachment, { signal } = {}) {
    try {
      const text = await attachment.file.text();
      signal?.throwIfAborted();
      return { ...attachment, status: { type: "complete" }, content: [{ type: "text", text }] };
    } catch (error) {
      if (!signal?.aborted) toast.error(`Could not read "${attachment.name}"`);
      throw error;
    }
  },
};

export const researchSuggestions = [
  {
    title: "Which agencies receive rulemaking power?",
    prompt: "Which executive agencies receive delegated rulemaking authority under the ingested statutes?",
  },
  {
    title: "How do reporting rules constrain discretion?",
    prompt: "Explain how statutory constraints affect discretion ranks on the 1 to 5 scale.",
  },
];
