import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { AssistantRuntimeProvider, useExternalStoreRuntime, type ThreadMessageLike } from "@assistant-ui/react";
import { toast } from "sonner";
import { Thread, type ThreadComponents } from "@/components/assistant-ui/elements/thread.aui";
import { ThreadList } from "@/components/assistant-ui/elements/thread-list.aui";
import { WorkspaceNavigation } from "@/components/workspace/WorkspaceNavigation";
import {
  PinnedDocuments,
  ResearchComposerInput,
  ResearchRetrieval,
  ResearchUserText,
  ResearchWaiting,
  ResearchWelcome,
} from "@/components/chat/ResearchChatSlots";
import { ResearchComposerContext, researchAttachments, researchSuggestions, type ResearchDocument } from "@/components/chat/researchChat";
import { Button } from "@/components/ui/button";
import { TooltipProvider } from "@/components/ui/tooltip";
import { useChat } from "@/hooks/useChat";
import { useDocuments } from "@/hooks/useDocuments";
import { useThreads } from "@/hooks/useThreads";
import { useAvailableModels } from "@/hooks/useAvailableModels";
import { useAuthContext } from "@/context/AuthContext";
import { useTheme } from "@/context/ThemeProvider";
import type { Message } from "@/types/message";
import "./research-chat.css";

type ChatMessage = Pick<Message, "id" | "role" | "content" | "created_at" | "toolCall"> & {
  streaming?: boolean;
};

function toThreadMessage(message: ChatMessage): ThreadMessageLike {
  return {
    id: message.id,
    role: message.role,
    content: message.content,
    createdAt: new Date(message.created_at),
    ...(message.role === "assistant" && {
      status: message.streaming ? { type: "running" } : { type: "complete", reason: "stop" },
      metadata: { custom: { toolCall: message.toolCall } },
    }),
  };
}

const researchComponents: ThreadComponents = {
  Welcome: ResearchWelcome,
  UserText: ResearchUserText,
  AssistantExtra: ResearchRetrieval,
  Indicator: ResearchWaiting,
  ComposerInput: ResearchComposerInput,
  ComposerDetails: PinnedDocuments,
};

export function ChatPage() {
  const { id: threadId } = useParams<{ id: string }>();
  const { activeWorkspace } = useAuthContext();
  const threadState = useThreads();

  return <ChatConversation key={`${activeWorkspace?.id ?? ""}:${threadId ?? ""}`} threadId={threadId} threadState={threadState} />;
}

function ChatConversation({ threadId, threadState }: { threadId?: string; threadState: ReturnType<typeof useThreads> }) {
  const navigate = useNavigate();
  const { session } = useAuthContext();
  const { isDark, toggleTheme } = useTheme();
  const { availableModels, loading: modelsLoading } = useAvailableModels();
  const { messages, loading, streaming, draftContent, activeTool, createdThreadId, sendMessage, stopGeneration } = useChat(threadId ?? null);
  const { documents } = useDocuments();
  const { threads, loading: threadsLoading, error: threadsError, createThread, deleteThread, renameThread, updateThreadModel, refetch } = threadState;
  const [pinnedDocuments, setPinnedDocuments] = useState<ResearchDocument[]>([]);
  const [modelSaving, setModelSaving] = useState(false);
  const creatingThread = useRef(false);
  const historyThreads = useMemo(() => threads.map(({ id, title, updated_at }) => ({
    id,
    title,
    status: "regular" as const,
    lastMessageAt: new Date(updated_at),
  })), [threads]);

  const activeThread = threads.find((thread) => thread.id === threadId);
  const currentModel = activeThread?.model || availableModels[0]?.value || "";
  const isKnownModel = availableModels.some(({ value }) => value === currentModel);

  useEffect(() => {
    if (!threadId && createdThreadId && !streaming) {
      void refetch();
      void navigate(`/chat/${createdThreadId}`, { replace: true });
    }
  }, [createdThreadId, navigate, refetch, streaming, threadId]);

  const threadMessages = useMemo<ChatMessage[]>(() => {
    const lastMessage = messages.at(-1);
    if (!streaming || lastMessage?.role !== "user") return messages;

    return [...messages, {
      id: `draft:${lastMessage.id}`,
      role: "assistant",
      content: draftContent,
      created_at: lastMessage.created_at,
      streaming: true,
      toolCall: activeTool ?? undefined,
    }];
  }, [activeTool, draftContent, messages, streaming]);

  const runtime = useExternalStoreRuntime({
    messages: threadMessages,
    convertMessage: toThreadMessage,
    isRunning: streaming,
    isLoading: loading,
    isDisabled: loading || !session,
    adapters: {
      attachments: researchAttachments,
      threadList: {
        threadId,
        threads: historyThreads,
        isLoading: threadsLoading,
        onSwitchToThread: (id) => navigate(`/chat/${id}`),
        onSwitchToNewThread: async () => {
          if (creatingThread.current || threadsLoading) return;
          creatingThread.current = true;
          try {
            const thread = await createThread({ title: "New conversation" });
            void navigate(`/chat/${thread.id}`);
          } catch {
            toast.error("Failed to create conversation");
          } finally {
            creatingThread.current = false;
          }
        },
        onRename: async (id, title) => {
          try {
            await renameThread(id, { title });
          } catch (error) {
            toast.error("Failed to rename conversation");
            throw error;
          }
        },
        onDelete: async (id) => {
          try {
            await deleteThread(id);
            if (window.location.pathname === `/chat/${id}`) void navigate("/chat", { replace: true });
          } catch {
            toast.error("Failed to delete conversation");
          }
        },
      },
    },
    suggestions: threadId ? undefined : researchSuggestions,
    onNew: async (message) => {
      let text = message.content.flatMap((part) => part.type === "text" ? [part.text] : []).join("").trim();
      const files = message.attachments ?? [];
      if (!text && !files.length) return;

      if (files.length) {
        const filenames = files.map(({ name }) => name).join(", ");
        const contents = files.map((file) => {
          const content = file.content.flatMap((part) => part.type === "text" ? [part.text] : []).join("");
          return files.length === 1 ? content : `[${file.name}]\n${content}`;
        }).join("\n\n");
        text = `[Attached File: ${filenames}]\nFile Content:\n${contents}\n\n---ATTACHMENT_BOUNDARY---\n\n${text}`;
      }

      if (pinnedDocuments.length) {
        const filenames = pinnedDocuments.map(({ filename }) => filename.split("/").pop()).join(", ");
        text = `[Pinned Files: ${filenames}]\n\n---PINNED_BOUNDARY---\n\n${text}`;
      }

      try {
        await sendMessage(text, threadId ?? createdThreadId ?? undefined, pinnedDocuments.map(({ id }) => id));
        setPinnedDocuments([]);
      } catch (error) {
        if (error instanceof Error && error.name === "AbortError") return;
        toast.error(error instanceof Error ? error.message : "Failed to send message");
      }
    },
    onCancel: async () => stopGeneration(),
  });

  async function changeModel(model: string) {
    if (!threadId) return;
    setModelSaving(true);
    try {
      await updateThreadModel(threadId, model);
      toast.success("Model updated");
    } catch {
      toast.error("Failed to update thread model");
    } finally {
      setModelSaving(false);
    }
  }

  return (
    <AssistantRuntimeProvider runtime={runtime}>
      <div className="workspace-layout flex h-dvh overflow-hidden bg-background text-foreground">
        <WorkspaceNavigation history={
          <section aria-label="Conversation history" className="min-h-0 flex-1 overflow-y-auto px-3 py-3">
            <h2 className="mb-2 px-2.5 text-xs font-semibold text-muted-foreground">Conversations</h2>
            <ThreadList />
            {threadsError && (
              <div role="status" className="mt-2 px-2.5 text-sm text-muted-foreground">
                Couldn’t load history. <button type="button" className="underline" onClick={() => void refetch()}>Retry</button>
              </div>
            )}
          </section>
        } />
        <main className="research-chat flex min-w-0 flex-1 flex-col bg-background text-foreground">
          <header className="border-b border-foreground/10">
            <div className="mx-auto flex min-h-14 max-w-[44rem] flex-wrap items-center gap-x-3 gap-y-2 px-4 py-2">
              <div className="order-2 min-w-0 flex-1 truncate text-sm font-semibold" title={activeThread?.title}>
                {activeThread?.title || "Research chat"}
              </div>
              {threadId && (
                <div className="order-4 flex basis-full items-center gap-2 text-sm text-muted-foreground sm:order-3 sm:basis-auto">
                  <label htmlFor="research-chat-model">Model</label>
                  <select
                    id="research-chat-model"
                    value={currentModel}
                    disabled={modelsLoading || modelSaving || !availableModels.length}
                    onChange={(event) => void changeModel(event.target.value)}
                    className="min-h-9 max-w-52 truncate rounded-lg border border-border bg-background px-2 text-sm text-foreground disabled:text-muted-foreground"
                  >
                    {currentModel && !isKnownModel && <option value={currentModel}>{currentModel}</option>}
                    {!currentModel && <option value="">{modelsLoading ? "Loading models…" : "Add keys in Settings"}</option>}
                    {availableModels.map(({ value, label }) => <option key={value} value={value}>{label}</option>)}
                  </select>
                </div>
              )}
              <Button type="button" variant="ghost" size="sm" onClick={toggleTheme} className="order-3 rounded-lg sm:order-4">
                {isDark ? "Light mode" : "Dark mode"}
              </Button>
            </div>
          </header>
          <div className="min-h-0 flex-1">
            <TooltipProvider>
              <ResearchComposerContext value={{ documents, pinnedDocuments, setPinnedDocuments }}>
                <Thread components={researchComponents} />
              </ResearchComposerContext>
            </TooltipProvider>
          </div>
        </main>
      </div>
    </AssistantRuntimeProvider>
  );
}
