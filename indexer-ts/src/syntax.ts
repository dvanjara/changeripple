import ts from "typescript";

import { property } from "./project.ts";

export type FunctionLike = ts.FunctionExpression | ts.ArrowFunction;

/** Remove wrappers that don't change the value: parentheses, `as`, `satisfies`, `!`. */
export function unwrap(node: ts.Expression): ts.Expression {
  while (
    ts.isParenthesizedExpression(node) || ts.isAsExpression(node) ||
    ts.isSatisfiesExpression(node) || ts.isNonNullExpression(node) ||
    ts.isTypeAssertionExpression(node)
  ) {
    node = node.expression;
  }
  return node;
}

export function asFunction(node: ts.Expression | undefined): FunctionLike | undefined {
  const value = node && unwrap(node);
  return value && (ts.isArrowFunction(value) || ts.isFunctionExpression(value))
    ? value
    : undefined;
}

export function lineOf(node: ts.Node, end = false): number {
  const file = node.getSourceFile();
  return file.getLineAndCharacterOfPosition(end ? node.end : node.getStart(file)).line + 1;
}

/** The names along a call chain: `test.describe.only(...)` gives ["test", "describe", "only"]. */
export function chain(node: ts.Expression): string[] {
  const value = unwrap(node);
  if (ts.isIdentifier(value)) return [value.text];
  if (ts.isPropertyAccessExpression(value)) return [...chain(value.expression), value.name.text];
  if (ts.isCallExpression(value)) return chain(value.expression);
  if (ts.isTaggedTemplateExpression(value)) return chain(value.tag);
  return [];
}

export function leftmost(node: ts.Expression): ts.Expression {
  for (;;) {
    const value = unwrap(node);
    if (
      ts.isPropertyAccessExpression(value) || ts.isElementAccessExpression(value) ||
      ts.isCallExpression(value) || ts.isAwaitExpression(value) || ts.isNewExpression(value)
    ) {
      node = value.expression;
    } else {
      return value;
    }
  }
}

/** The expression a name is called through, if this name is what gets called. */
export function isCallee(name: ts.Node): boolean {
  let node = name;
  if (ts.isPropertyAccessExpression(node.parent) && node.parent.name === node) node = node.parent;
  while (ts.isExpression(node)) {
    const parent = node.parent;
    if (
      ts.isParenthesizedExpression(parent) || ts.isNonNullExpression(parent) ||
      ts.isAsExpression(parent) || ts.isSatisfiesExpression(parent)
    ) {
      node = parent;
      continue;
    }
    if (ts.isCallExpression(parent) || ts.isNewExpression(parent)) return parent.expression === node;
    if (ts.isTaggedTemplateExpression(parent)) return parent.tag === node;
    if (ts.isJsxOpeningElement(parent) || ts.isJsxSelfClosingElement(parent)) {
      return parent.tagName === node;
    }
    return ts.isDecorator(parent);
  }
  return false;
}

/** True for names that declare something or label a property, so they refer to nothing. */
export function isLabel(name: ts.Identifier | ts.PrivateIdentifier): boolean {
  const parent = name.parent;
  if (ts.isShorthandPropertyAssignment(parent)) return parent.name !== name;
  if (ts.isBindingElement(parent)) return parent.initializer !== name;
  if (ts.isPropertyAccessExpression(parent) || ts.isExportAssignment(parent)) return false;
  if (ts.isJsxClosingElement(parent)) return true;
  if ("name" in parent && parent.name === name) return true;
  return ts.isLabeledStatement(parent) || ts.isBreakOrContinueStatement(parent) ||
    ts.isMetaProperty(parent) || ts.isJsxNamespacedName(parent);
}

const VERBS = new Set(["get", "post", "put", "patch", "delete", "head", "options"]);

export function isVerb(name: string | undefined): name is string {
  return name !== undefined && VERBS.has(name);
}

export type Constant = (name: ts.Expression) => ts.Expression | undefined;

/** Work out a string without running code. Unknown parts become `{}`. */
export function text(node: ts.Expression | undefined, constant: Constant, depth = 0): string {
  if (!node || depth > 8) return "{}";
  const value = unwrap(node);
  const next = (part: ts.Expression): string => text(part, constant, depth + 1);
  if (ts.isStringLiteralLike(value)) return value.text;
  if (ts.isTemplateExpression(value)) {
    return value.head.text +
      value.templateSpans.map((span) => next(span.expression) + span.literal.text).join("");
  }
  if (ts.isBinaryExpression(value) && value.operatorToken.kind === ts.SyntaxKind.PlusToken) {
    return next(value.left) + next(value.right);
  }
  if (ts.isIdentifier(value) || ts.isPropertyAccessExpression(value)) {
    const found = constant(value);
    if (found) return next(found);
  }
  return "{}";
}

export interface HttpCall {
  method: string;
  path: string;
}

/** Recognise fetch(url), axios.get(url), client.post({ url }) and request({ method, url }). */
export function httpCall(call: ts.CallExpression, constant: Constant): HttpCall | undefined {
  const name = chain(call.expression).at(-1);
  const callee = unwrap(call.expression);
  if (ts.isCallExpression(callee) || ts.isElementAccessExpression(callee)) return undefined;
  for (const argument of call.arguments.slice(0, 2)) {
    const options = unwrap(argument);
    if (!ts.isObjectLiteralExpression(options)) continue;
    const url = property(options, "url");
    const path = url && knownPath(text(url, constant));
    const method = property(options, "method");
    if (path && (isVerb(name) || method)) {
      return { method: isVerb(name) ? name.toUpperCase() : methodOf(method, constant), path };
    }
  }
  const path = knownPath(text(call.arguments[0], constant));
  if (!path) return undefined;
  if (isVerb(name) && ts.isPropertyAccessExpression(callee)) {
    return { method: name.toUpperCase(), path };
  }
  if (name === undefined || !["fetch", "$fetch", "axios", "ky", "ofetch"].includes(name)) {
    return undefined;
  }
  const options = call.arguments[1] && unwrap(call.arguments[1]);
  const method = options && ts.isObjectLiteralExpression(options)
    ? property(options, "method")
    : undefined;
  return { method: method ? methodOf(method, constant) : "GET", path };
}

function methodOf(method: ts.Expression | undefined, constant: Constant): string {
  const value = text(method, constant).toUpperCase();
  return /^[A-Z]+$/.test(value) ? value : "ANY";
}

/** Drop the server name, query and fragment. Undefined when no fixed part is left. */
export function knownPath(url: string): string | undefined {
  const path = url
    .replace(/^[a-z][a-z+.-]*:\/\/[^/?#]*/i, "")
    .replace(/^\{\}(?=\/)/, "")
    .replace(/[?#].*$/, "");
  return path === "" && url.includes("://") ? "/" : path.startsWith("/") ? path : undefined;
}
