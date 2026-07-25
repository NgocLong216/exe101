import React, { useMemo } from "react";
import Markdown from "react-native-markdown-display";

type AiMessageContentProps = {
  text?: string;
};

const markdownStyles = {
  body: {
    color: "#1E293B",
    fontSize: 15,
    lineHeight: 22,
  },
  paragraph: {
    marginTop: 0,
    marginBottom: 8,
  },
  strong: {
    color: "#0F172A",
    fontWeight: "700" as const,
  },
  ordered_list: {
    marginTop: 4,
    marginBottom: 6,
  },
  bullet_list: {
    marginTop: 2,
    marginBottom: 6,
  },
  list_item: {
    marginBottom: 5,
  },
  bullet_list_icon: {
    color: "#12A94A",
    marginRight: 7,
  },
  ordered_list_icon: {
    color: "#12A94A",
    fontWeight: "700" as const,
    marginRight: 7,
  },
  link: {
    color: "#168A3E",
  },
};

function normalizeAiMarkdown(text: string) {
  return text
    .replace(/\r\n/g, "\n")
    // Some AI responses omit the line break immediately before a numbered result.
    .replace(/([^\n])(\d+\.\s+\*\*)/g, "$1\n\n$2")
    // Give metadata rows enough room to be parsed as nested Markdown list items.
    .replace(/([^\n])(\s+\*\s+\*\*(?:Địa chỉ|Rating|Lý do phù hợp):\*\*)/gi, "$1\n$2")
    .trim();
}

export default function AiMessageContent({ text = "" }: AiMessageContentProps) {
  const content = useMemo(() => normalizeAiMarkdown(text), [text]);

  return <Markdown style={markdownStyles}>{content}</Markdown>;
}
