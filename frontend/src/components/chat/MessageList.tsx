import { AuiIf, MessagePrimitive, ThreadPrimitive, useAuiState } from "@assistant-ui/react";
import { MessageBubble } from "./MessageBubble";
import { StreamingIndicator } from "./StreamingIndicator";
import { ToolIndicator } from "./ToolIndicator";
import type { Message } from "@/types/message";

function ChatMessage() {
  const message = useAuiState((state) => state.message);
  const content = message.content.flatMap((part) => part.type === "text" ? [part.text] : []).join("");
  const toolCall = message.metadata.custom?.toolCall as Message["toolCall"];
  const streaming = message.role === "assistant" && message.status.type === "running";

  const sources = toolCall && (
    <div className="flex w-full justify-start pl-2">
      <ToolIndicator status={toolCall.status} results={toolCall.results} filters={toolCall.filters} />
    </div>
  );

  return (
    <MessagePrimitive.Root className="space-y-1.5">
      {streaming && sources}
      {streaming && !content && !toolCall && <StreamingIndicator />}
      {(!streaming || content) && <MessageBubble message={{ role: message.role, content }} />}
      {!streaming && sources}
    </MessagePrimitive.Root>
  );
}

export function MessageList() {
  return (
    <ThreadPrimitive.Viewport className="flex-1 min-h-0 overflow-y-auto px-4">
      <AuiIf condition={(state) => state.thread.isLoading}>
        <div role="status" className="flex h-full items-center justify-center text-sm text-muted-foreground">
          Loading conversation…
        </div>
      </AuiIf>
      <AuiIf condition={(state) => !state.thread.isLoading && state.thread.isEmpty}>
        <div className="flex h-full items-center justify-center text-sm text-muted-foreground">
          Send a message to start the conversation.
        </div>
      </AuiIf>
      <div className="space-y-4 py-4">
        <ThreadPrimitive.Messages>{() => <ChatMessage />}</ThreadPrimitive.Messages>
      </div>
    </ThreadPrimitive.Viewport>
  );
}
