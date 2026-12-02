interface ParsedMessage {
  fileName?: string;
  pinnedNames?: string;
  userQuery: string;
}

export function parseUserMessage(content: string): ParsedMessage {
  let pinnedNames: string | undefined;
  let fileName: string | undefined;
  let userQuery = content;

  // 1. Extract Pinned files if present
  if (userQuery.includes("---PINNED_BOUNDARY---")) {
    const parts = userQuery.split("---PINNED_BOUNDARY---\n\n");
    const pinnedPart = parts[0];
    userQuery = parts[1] || "";

    const match = pinnedPart.match(/^\[Pinned Files: ([^\]]+)\]/);
    if (match) {
      pinnedNames = match[1];
    }
  }

  // 2. Extract Attached files if present
  if (userQuery.includes("---ATTACHMENT_BOUNDARY---")) {
    const parts = userQuery.split("---ATTACHMENT_BOUNDARY---\n\n");
    const attachmentPart = parts[0];
    userQuery = parts[1] || "";

    const match = attachmentPart.match(/^\[Attached File: ([^\]]+)\]/);
    if (match) {
      fileName = match[1];
    }
  } else {
    const attachmentHeader = "[Attached File: ";
    if (userQuery.startsWith(attachmentHeader)) {
      const endHeaderIndex = userQuery.indexOf("]\nFile Content:\n");
      if (endHeaderIndex !== -1) {
        fileName = userQuery.slice(attachmentHeader.length, endHeaderIndex);
        const rest = userQuery.slice(endHeaderIndex + "]\nFile Content:\n".length);

        const lastDoubleNewline = rest.lastIndexOf("\n\n");
        if (lastDoubleNewline !== -1) {
          userQuery = rest.slice(lastDoubleNewline + 2);
        } else {
          userQuery = "";
        }
      }
    }
  }

  return { pinnedNames, fileName, userQuery };
}
