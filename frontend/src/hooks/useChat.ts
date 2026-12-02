import { useCallback, useEffect, useRef, useState } from "react";
import { apiFetch } from "@/lib/api";
import { postSse } from "@/lib/sse";
import { useAuthContext } from "@/context/AuthContext";
import type { Message } from "@/types/message";
import type { ThreadWithMessages } from "@/types/thread";

interface UseChatReturn {
  messages: Message[];
  loading: boolean;
  streaming: boolean;
  draftContent: string;
  activeTool: NonNullable<Message["toolCall"]> | null;
  createdThreadId: string | null;
  sendMessage: (text: string, threadId?: string, pinnedDocumentIds?: string[], dashboardId?: string) => Promise<string | null>;
  stopGeneration: () => void;
}

/**
 * Manages message history and SSE chat for a given thread.
 * Delta tokens are appended immutably to a draft string during streaming.
 * On "done" the draft becomes a persisted message.
 */
export function useChat(threadId: string | null): UseChatReturn {
  const { session, activeWorkspace } = useAuthContext();
  const jwt = session?.access_token ?? "";

  const [messages, setMessages] = useState<Message[]>([]);
  const [loadedThreadId, setLoadedThreadId] = useState<string | null>(null);
  const [streaming, setStreaming] = useState(false);
  const [draftContent, setDraftContent] = useState("");
  const [activeTool, setActiveTool] = useState<UseChatReturn["activeTool"]>(null);
  const [createdThreadId, setCreatedThreadId] = useState<string | null>(null);

  const abortRef = useRef<AbortController | null>(null);
  const timeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const stopGeneration = useCallback(() => {
    if (abortRef.current) {
      abortRef.current.abort();
      abortRef.current = null;
    }
    if (timeoutRef.current) {
      clearTimeout(timeoutRef.current);
      timeoutRef.current = null;
    }
    setStreaming(false);
    setDraftContent("");
    setActiveTool(null);
  }, []);

  const resetTimeout = useCallback(() => {
    if (timeoutRef.current) {
      clearTimeout(timeoutRef.current);
    }
    timeoutRef.current = setTimeout(() => {
      if (abortRef.current) {
        abortRef.current.abort();
        abortRef.current = null;
      }
      setStreaming(false);
      setDraftContent("");
      setActiveTool(null);
      
      // Append timeout error message
      const errorMsg: Message = {
        id: crypto.randomUUID(),
        thread_id: threadId ?? "",
        user_id: "",
        role: "assistant",
        content: "Error: The request timed out due to server inactivity. Please try again or click Stop.",
        provider_response_id: null,
        tokens_input: null,
        tokens_output: null,
        created_at: new Date().toISOString(),
      };
      setMessages((prev) => [...prev, errorMsg]);
    }, 60000); // 60 seconds inactivity timeout (free models can be slow)
  }, [threadId]);

  const clearInactivityTimeout = useCallback(() => {
    if (timeoutRef.current) {
      clearTimeout(timeoutRef.current);
      timeoutRef.current = null;
    }
  }, []);

  // Cancel the stream and timer when the chat unmounts.
  useEffect(() => {
    return () => {
      abortRef.current?.abort();
      abortRef.current = null;
      clearInactivityTimeout();
    };
  }, [clearInactivityTimeout]);

  // Load messages when thread changes
  useEffect(() => {
    const controller = new AbortController();
    const request = threadId && jwt
      ? apiFetch<ThreadWithMessages>(`/api/threads/${threadId}`, jwt, { signal: controller.signal })
      : Promise.resolve(null);
    request
      .then((data) => {
        if (!controller.signal.aborted) setMessages(data?.messages ?? []);
      })
      .catch(() => {
        if (!controller.signal.aborted) setMessages([]);
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoadedThreadId(threadId);
      });
    return () => controller.abort();
  }, [threadId, jwt]);

  const sendMessage = useCallback(
    async (text: string, overrideThreadId?: string, pinnedDocumentIds?: string[], dashboardId?: string): Promise<string | null> => {
      if (!jwt || abortRef.current) return null;

      const targetThreadId = overrideThreadId ?? threadId;

      // Append user message optimistically (immutable)
      const userMsg: Message = {
        id: crypto.randomUUID(),
        thread_id: targetThreadId ?? "",
        user_id: "",
        role: "user",
        content: text,
        provider_response_id: null,
        tokens_input: null,
        tokens_output: null,
        created_at: new Date().toISOString(),
      };
      setMessages((prev) => [...prev, userMsg]);

      setStreaming(true);
      setDraftContent("");
      setActiveTool(null);
      let newThreadId: string | null = null;
      let accumulated = "";
      let currentToolCall: UseChatReturn["activeTool"] = null;

      const controller = new AbortController();
      abortRef.current = controller;
      resetTimeout();

      try {
        await postSse(
          "/api/chat/stream",
          { 
            thread_id: targetThreadId, 
            message: text,
            workspace_id: activeWorkspace?.id ?? "PRODUCTION",
            pinned_document_ids: pinnedDocumentIds,
            dashboard_id: dashboardId
          },
          jwt,
          {
            onThread: ({ thread_id }) => {
              newThreadId = thread_id;
              setCreatedThreadId(thread_id);
              resetTimeout();
            },
            onDelta: ({ text: chunk }) => {
              accumulated += chunk;
              setDraftContent((prev) => prev + chunk);
              resetTimeout();
            },
            onTool: (data) => {
              currentToolCall = data;
              setActiveTool(data);
              resetTimeout();
            },
            onDone: ({ message_id }) => {
              resetTimeout();
              const assistantMsg: Message = {
                id: message_id,
                thread_id: targetThreadId ?? newThreadId ?? "",
                user_id: "",
                role: "assistant",
                content: accumulated,
                provider_response_id: null,
                tokens_input: null,
                tokens_output: null,
                created_at: new Date().toISOString(),
                toolCall: currentToolCall ?? undefined,
              };
              setMessages((prev) => [...prev, assistantMsg]);
            },
            onError: ({ message }) => {
              throw new Error(message);
            },
          },
          controller.signal
        );
      } finally {
        if (abortRef.current === controller) {
          abortRef.current = null;
          clearInactivityTimeout();
          setDraftContent("");
          setActiveTool(null);
          setStreaming(false);
        }
      }

      return newThreadId;
    },
    [jwt, threadId, resetTimeout, clearInactivityTimeout, activeWorkspace]
  );

  const loading = !!threadId && loadedThreadId !== threadId;
  return { messages, loading, streaming, draftContent, activeTool, createdThreadId, sendMessage, stopGeneration };
}
