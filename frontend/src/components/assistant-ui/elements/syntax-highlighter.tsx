import { makePrismSyntaxHighlighter } from "@assistant-ui/react-syntax-highlighter/full";
import type { SyntaxHighlighterProps } from "@assistant-ui/react-markdown";

import {
  coldarkCold,
  coldarkDark,
} from "react-syntax-highlighter/dist/cjs/styles/prism";

const syntaxHighlighterCustomStyle = {
  // Unset so the markdown Pre's theme surface shows instead of the Prism theme's own background.
  background: undefined,
  margin: 0,
  width: "100%",
  padding: "0.875rem",
};

const LightSyntaxHighlighter = makePrismSyntaxHighlighter({
  style: coldarkCold,
  customStyle: syntaxHighlighterCustomStyle,
  className: "dark:hidden",
});

const DarkSyntaxHighlighter = makePrismSyntaxHighlighter({
  style: coldarkDark,
  customStyle: syntaxHighlighterCustomStyle,
  className: "hidden dark:block",
});

const languageAliases: Record<string, string> = {
  js: "javascript",
  ts: "typescript",
  py: "python",
  sh: "bash",
  yml: "yaml",
};

export function SyntaxHighlighter(props: SyntaxHighlighterProps) {
  const language = props.language.toLowerCase();
  const prismLanguage = languageAliases[language] ?? language;
  return (
    <>
      <LightSyntaxHighlighter {...props} language={prismLanguage} />
      <DarkSyntaxHighlighter {...props} language={prismLanguage} />
    </>
  );
}
