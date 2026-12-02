import { useEffect, useMemo } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { AssistantRuntimeProvider, useExternalStoreRuntime, type ThreadMessageLike } from "@assistant-ui/react";
import { toast } from "sonner";
import { Thread, type ThreadComponents } from "@/components/assistant-ui/elements/thread.aui";
import { Button } from "@/components/ui/button";
import { TooltipProvider } from "@/components/ui/tooltip";
import { useAuthContext } from "@/context/AuthContext";
import { useTheme } from "@/context/ThemeProvider";
import { useChat } from "@/hooks/useChat";
import { parseUserMessage } from "@/lib/chatMessage";
import type { Message } from "@/types/message";
import "./research-chat.css";

type PreviewMessage = Pick<Message, "id" | "role" | "content" | "created_at"> & { streaming?: true };

function toThreadMessage(message: PreviewMessage): ThreadMessageLike {
  let content = message.content;
  if (message.role === "user") {
    const { fileName, pinnedNames, userQuery } = parseUserMessage(content);
    content = [fileName && `Attached: ${fileName}`, pinnedNames && `Pinned: ${pinnedNames}`, userQuery]
      .filter(Boolean)
      .join("\n\n");
  }

  return {
    id: message.id,
    role: message.role,
    content,
    createdAt: new Date(message.created_at),
    ...(message.streaming && { status: { type: "running" } }),
  };
}

const previewComponents: ThreadComponents = {
  Welcome: () => <h1 className="mb-6 px-2 text-2xl font-medium tracking-tight">Ask about a statute</h1>,
};

export default function ChatPreviewPage() {
  const { id } = useParams<{ id: string }>();
  const { activeWorkspace } = useAuthContext();

  return <PreviewConversation key={`${activeWorkspace?.id ?? ""}:${id ?? ""}`} threadId={id} />;
}

function PreviewConversation({ threadId }: { threadId?: string }) {
  const navigate = useNavigate();
  const { session } = useAuthContext();
  const { isDark, toggleTheme } = useTheme();
  const { messages, loading, streaming, draftContent, createdThreadId, sendMessage, stopGeneration } = useChat(threadId ?? null);

  useEffect(() => {
    if (!threadId && createdThreadId && !streaming) {
      void navigate(`/chat/preview/${createdThreadId}`, { replace: true });
    }
  }, [createdThreadId, navigate, streaming, threadId]);

  const threadMessages = useMemo<PreviewMessage[]>(() => {
    const lastMessage = messages.at(-1);
    if (!streaming || lastMessage?.role !== "user") return messages;

    return [...messages, {
      id: `draft:${lastMessage.id}`,
      role: "assistant",
      content: draftContent,
      created_at: lastMessage.created_at,
      streaming: true,
    }];
  }, [draftContent, messages, streaming]);

  const runtime = useExternalStoreRuntime({
    messages: threadMessages,
    convertMessage: toThreadMessage,
    isRunning: streaming,
    isLoading: loading,
    isDisabled: loading || !session,
    onNew: async (message) => {
      const text = message.content.flatMap((part) => part.type === "text" ? [part.text] : []).join("").trim();
      if (!text) return;

      try {
        await sendMessage(text, threadId ?? createdThreadId ?? undefined);
      } catch (error) {
        if (error instanceof Error && error.name === "AbortError") return;
        toast.error(error instanceof Error ? error.message : "Failed to send message");
      }
    },
    onCancel: async () => stopGeneration(),
  });

  return (
    <main className="research-chat flex h-dvh flex-col bg-background text-foreground">
      <header className="border-b border-foreground/10">
        <div className="mx-auto flex min-h-14 max-w-[44rem] items-center justify-between gap-3 px-4">
          <Link to={threadId ? `/chat/${threadId}` : "/chat"} className="rounded-md text-sm underline-offset-4 hover:underline focus-visible:outline-2">
            Back to chat
          </Link>
          <span className="text-sm font-medium">Chat preview</span>
          <Button type="button" variant="ghost" size="sm" onClick={toggleTheme} className="rounded-lg">
            {isDark ? "Light mode" : "Dark mode"}
          </Button>
        </div>
      </header>
      <div className="min-h-0 flex-1">
        <TooltipProvider>
          <AssistantRuntimeProvider runtime={runtime}>
            <Thread components={previewComponents} />
          </AssistantRuntimeProvider>
        </TooltipProvider>
      </div>
    </main>
  );
}
