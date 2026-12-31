import { createHash } from "node:crypto";
import ts from "typescript";

/** Hash code by its tokens, so comments, whitespace, quotes and trailing commas don't matter. */
export function hashTokens(
  nodes: readonly ts.Node[],
  sourceFile: ts.SourceFile,
  skip: (node: ts.Node) => boolean = () => false,
): string {
  const tokens: string[] = [];
  const add = (node: ts.Node): void => {
    if (skip(node) || node.kind === ts.SyntaxKind.JSDoc) return;
    if (ts.isStringLiteral(node) || ts.isNoSubstitutionTemplateLiteral(node)) {
      tokens.push(JSON.stringify(node.text));
    } else if (ts.isJsxText(node)) {
      const text = node.text.replace(/\s+/g, " ").trim();
      if (text) tokens.push(JSON.stringify(text));
    } else {
      const children = node.getChildren(sourceFile);
      if (children.length > 0) children.forEach(add);
      else if (node.getWidth(sourceFile) > 0) push(tokens, node.getText(sourceFile));
    }
  };
  nodes.forEach(add);
  return createHash("sha256").update(tokens.join("\n")).digest("hex").slice(0, 16);
}

function push(tokens: string[], text: string): void {
  if (text === ";") return;
  if (/^[)\]}]$/.test(text) && tokens.at(-1) === ",") tokens.pop();
  tokens.push(text);
}
