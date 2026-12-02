import { useContext, useId, useRef, useState, type ComponentProps, type KeyboardEvent } from "react";
import { ComposerPrimitive, useAui, useAuiState, type TextMessagePartProps } from "@assistant-ui/react";
import { useParams } from "react-router-dom";
import { Paperclip, X } from "lucide-react";
import { ResearchComposerContext } from "./researchChat";
import { ToolIndicator } from "./ToolIndicator";
import { parseUserMessage } from "@/lib/chatMessage";
import { cn } from "@/lib/utils";
import type { ResearchDocument } from "./researchChat";
import type { Message } from "@/types/message";

export function ResearchWelcome() {
  const { id } = useParams();
  if (id) {
    return <p className="mb-5 px-2 text-base text-muted-foreground">Send a message to start this conversation.</p>;
  }
  return <h1 className="mb-5 px-2 text-3xl font-semibold tracking-tight sm:text-4xl">Ask about a statute</h1>;
}

export function ResearchUserText({ text }: TextMessagePartProps) {
  const [expanded, setExpanded] = useState(false);
  const { fileName, pinnedNames, userQuery } = parseUserMessage(text);
  const long = userQuery.length > 300 || userQuery.split("\n").length > 5;
  return (
    <div className="min-w-0">
      {(fileName || pinnedNames) && (
        <div className="mb-1 space-y-1 text-xs text-muted-foreground">
          {pinnedNames && <p>Pinned: {pinnedNames}</p>}
          {fileName && <p>Attached: {fileName}</p>}
        </div>
      )}
      <p className={cn("whitespace-pre-wrap wrap-break-word", long && !expanded && "line-clamp-5")}>{userQuery}</p>
      {long && (
        <button type="button" onClick={() => setExpanded(!expanded)} aria-expanded={expanded} className="mt-2 text-sm underline underline-offset-4">
          {expanded ? "Show less" : "Read more"}
        </button>
      )}
    </div>
  );
}

export function ResearchRetrieval() {
  const tool = useAuiState((state) => state.message.metadata.custom?.toolCall as Message["toolCall"]);
  if (!tool) return null;
  return <div className="my-2"><ToolIndicator status={tool.status} results={tool.results} filters={tool.filters} /></div>;
}

export function ResearchWaiting() {
  const tool = useAuiState((state) => state.message.metadata.custom?.toolCall);
  if (tool) return null;
  return <span role="status" className="text-sm text-muted-foreground">Waiting for a reply…</span>;
}

export function PinnedDocuments() {
  const context = useContext(ResearchComposerContext);
  const running = useAuiState((state) => state.thread.isRunning);
  if (!context?.pinnedDocuments.length) return null;

  return (
    <ul aria-label="Pinned documents" className="flex flex-wrap gap-2 px-2">
      {context.pinnedDocuments.map((doc) => {
        const name = doc.filename.split("/").pop() || doc.filename;
        return (
          <li key={doc.id} className="flex min-w-0 items-center gap-2 rounded-md bg-muted px-2 py-1 text-xs">
            <Paperclip aria-hidden="true" className="size-3 shrink-0" />
            <span className="truncate">{name}</span>
            <button type="button" disabled={running} aria-label={`Remove ${name}`} onClick={() => context.setPinnedDocuments((docs) => docs.filter(({ id }) => id !== doc.id))}>
              <X aria-hidden="true" className="size-4" />
            </button>
          </li>
        );
      })}
    </ul>
  );
}

export function ResearchComposerInput(props: ComponentProps<typeof ComposerPrimitive.Input>) {
  const context = useContext(ResearchComposerContext);
  const aui = useAui();
  const value = useAuiState((state) => state.composer.text);
  const running = useAuiState((state) => state.thread.isRunning);
  const input = useRef<HTMLTextAreaElement>(null);
  const listId = useId();
  const hintId = useId();
  const [mention, setMention] = useState<{ start: number; end: number; query: string } | null>(null);
  const [activeIndex, setActiveIndex] = useState(0);

  const match = !running && mention && value.slice(mention.start, mention.end) === `@${mention.query}` ? mention : null;
  const documents = match ? (context?.documents ?? []).filter((doc) =>
    (doc.status === "completed" || (context?.allowFailedDocuments && doc.status === "failed")) &&
    doc.filename.toLowerCase().includes(match.query.toLowerCase())
  ) : [];
  const hasResults = documents.length > 0;
  const selectedIndex = Math.min(activeIndex, documents.length - 1);

  function pinDocument(doc: ResearchDocument) {
    if (!match) return;
    context?.setPinnedDocuments((docs) => docs.some(({ id }) => id === doc.id) ? docs : [...docs, doc]);
    aui.composer.setText(value.slice(0, match.start) + value.slice(match.end));
    setMention(null);
    requestAnimationFrame(() => {
      input.current?.focus();
      input.current?.setSelectionRange(match.start, match.start);
    });
  }

  function handleKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (!hasResults || event.nativeEvent.isComposing) return;
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      const step = event.key === "ArrowDown" ? 1 : -1;
      const next = (selectedIndex + step + documents.length) % documents.length;
      setActiveIndex(next);
      document.getElementById(`${listId}-${next}`)?.scrollIntoView({ block: "nearest" });
    } else if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      pinDocument(documents[selectedIndex]);
    } else if (event.key === "Escape") {
      event.preventDefault();
      setMention(null);
    }
  }

  return (
    <>
      {hasResults && (
        <ul id={listId} role="listbox" aria-label="Documents to pin" className="absolute inset-x-0 bottom-full z-20 mb-2 max-h-48 overflow-y-auto rounded-[10px] bg-popover p-1 text-popover-foreground shadow-md">
          {documents.map((doc, index) => (
            <li
              key={doc.id}
              id={`${listId}-${index}`}
              role="option"
              aria-selected={selectedIndex === index}
              className="cursor-pointer break-all rounded-lg px-3 py-2 text-sm aria-selected:bg-muted hover:bg-muted"
              onPointerDown={(event) => event.preventDefault()}
              onClick={() => pinDocument(doc)}
            >
              {doc.filename}
            </li>
          ))}
        </ul>
      )}
      <ComposerPrimitive.Input
        {...props}
        ref={input}
        disabled={running}
        addAttachmentOnPaste={false}
        aria-describedby={hintId}
        aria-controls={hasResults ? listId : undefined}
        aria-activedescendant={hasResults ? `${listId}-${selectedIndex}` : undefined}
        onChange={(event) => {
          const { value, selectionStart } = event.currentTarget;
          const end = selectionStart ?? value.length;
          const query = /@([a-zA-Z0-9_./-]*)$/.exec(value.slice(0, end));
          setMention(query ? { start: end - query[0].length, end, query: query[1] } : null);
          setActiveIndex(0);
        }}
        onKeyDown={handleKeyDown}
      />
      <span id={hintId} className="px-2.5 text-xs text-muted-foreground">{context?.documentHint ?? "Type @ to pin a workspace document."}</span>
    </>
  );
}

export function CampaignResearchWelcome() {
  return (
    <div className="mb-6 flex flex-col gap-2 px-2">
      <h2 className="text-xl font-medium tracking-tight">Ask about this campaign</h2>
      <p className="max-w-md text-sm leading-relaxed text-muted-foreground">
        Answers use documents linked to this campaign. Type @ to pin a document.
      </p>
    </div>
  );
}
