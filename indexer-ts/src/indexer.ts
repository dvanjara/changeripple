import path from "node:path/posix";
import ts from "typescript";

import type { IndexDocument, Link, NodeKind, Request, Unresolved } from "./document.ts";
import { compare, Graph } from "./graph.ts";
import { hashTokens } from "./hash.ts";
import { Files, keyOf, loadProjects, property } from "./project.ts";
import type { Project } from "./project.ts";
import {
  asFunction, chain, httpCall, isCallee, isLabel, isVerb, knownPath, leftmost, lineOf, text, unwrap,
} from "./syntax.ts";

const TEST_FILE = /(?:^|\/)__tests__\/|\.(?:test|spec)\.[^/]+$/;
const TEST_LIBRARIES = new Set([
  "@playwright/test", "vitest", "@jest/globals", "bun:test", "node:test", "mocha",
]);
const TEST_NAMES = new Set(["test", "it", "describe", "suite"]);
const HOOKS = new Set(["beforeEach", "beforeAll", "afterEach", "afterAll", "before", "after"]);
const NOT_TESTS = new Set([
  "use", "extend", "step", "info", "configure", "setTimeout", "slow", "expect", "skip", "fixme",
  "fail",
]);

/** The graph nodes that a piece of code belongs to. A test hook belongs to several tests. */
interface Owner {
  ids: string[];
}

interface ImportUse {
  node: ts.Node;
  target: string;
  used: boolean;
}

interface Router {
  routes: { call: ts.CallExpression; method: string; path: string; file: string }[];
  mounts: { parent: string; prefix: string }[];
}

interface Target {
  declaration: ts.Declaration;
  via: string[];
}

export function indexRepository(request: Request): IndexDocument {
  return new Indexer(request).run();
}

class Indexer {
  readonly #graph = new Graph();
  readonly #files: Files;
  readonly #projects: Project[];
  readonly #owners = new Map<string, Owner>();
  readonly #links: Link[] = [];
  readonly #unresolved: Unresolved[] = [];
  /** Calls on values of unknown type. They matter only if the repo defines such a method. */
  readonly #unknownCalls: { name: string; node: ts.Node }[] = [];
  readonly #memberNames = new Set<string>();
  readonly #subtypes = new Map<string, Set<string>>();
  readonly #typeMembers: { from: string; type: string; member: string; node: ts.Node }[] = [];
  readonly #routers = new Map<string, Router>();
  readonly #pages: { id: string; route: string; root: boolean; component?: string }[] = [];
  #resolved = 0;
  #external = 0;

  // State for the file being visited
  #project!: Project;
  #checker!: ts.TypeChecker;
  #imports = new Map<ts.Node, ImportUse>();

  constructor(request: Request) {
    this.#files = new Files(request);
    this.#projects = loadProjects(request, this.#files);
  }

  run(): IndexDocument {
    this.#eachFile((file) => { this.#declareFile(file); });
    this.#eachFile((file) => { this.#findRouters(file, file); });
    this.#declareRoutes();
    this.#eachFile((file) => { this.#visitFile(file); });
    this.#connectPages();
    this.#connectImplementations();
    this.#settleUnknownCalls();
    const position = (a: Unresolved | Link, b: Unresolved | Link): number =>
      compare(a.file, b.file) || a.line - b.line;
    return {
      schema_version: 1,
      nodes: [...this.#graph.nodes.values()].sort((a, b) => compare(a.id, b.id)),
      edges: this.#graph.edges(),
      links: this.#links.sort(position),
      unresolved: this.#unresolved.sort(position),
      stats: {
        resolved: this.#resolved,
        external: this.#external,
        unresolved: this.#unresolved.length,
      },
    };
  }

  #eachFile(action: (file: ts.SourceFile) => void): void {
    for (const project of this.#projects) {
      this.#project = project;
      this.#checker = project.program.getTypeChecker();
      project.own.forEach(action);
    }
  }

  // ---- Step 1: declare a node for every symbol

  #declareFile(file: ts.SourceFile): void {
    const name = this.#files.relative(file.fileName);
    this.#graph.node(name, "", "file", file);
    const moduleId = this.#graph.node(name, "", "module", file);
    this.#own(file, moduleId);
    const isTest = TEST_FILE.test(name) || file.statements.some(
      (s) => ts.isImportDeclaration(s) && ts.isStringLiteral(s.moduleSpecifier) &&
        TEST_LIBRARIES.has(s.moduleSpecifier.text) && this.#testNames(file).size > 0,
    );
    for (const statement of file.statements) this.#declareStatement(name, statement, "");
    if (isTest) this.#declareTests(name, file, this.#testNames(file), "", { ids: [] });
    const node = this.#graph.nodes.get(moduleId);
    if (node) {
      const skip = (n: ts.Node): boolean =>
        n !== file && (ts.isImportDeclaration(n) || this.#owners.has(key(n)));
      node.body_hash = hashTokens(file.statements, file, skip);
    }
  }

  #own(node: ts.Node, ...ids: string[]): void {
    this.#owners.set(key(node), { ids });
  }

  #declare(file: string, name: string, kind: NodeKind, node: ts.Node, value?: ts.Node): string {
    const source = node.getSourceFile();
    const implementation = value ?? node;
    const body = "body" in implementation ? (implementation.body as ts.Node | undefined) : undefined;
    const owned = (n: ts.Node): boolean => n !== node && n !== value && this.#owners.has(key(n));
    const id = this.#graph.node(file, name, kind, node, {
      signature: hashTokens([node], source, (n) => n === body || owned(n) ||
        (body === undefined && n === value)),
      body: hashTokens([body ?? value ?? node], source, owned),
    });
    this.#own(node, id);
    if (kind === "method") this.#memberNames.add(name.slice(name.lastIndexOf(".") + 1));
    return id;
  }

  #declareStatement(file: string, statement: ts.Statement, prefix: string): void {
    if (ts.isFunctionDeclaration(statement)) {
      const name = prefix + (statement.name?.text ?? "default");
      const id = `${file}#${name}:function`;
      // Overloads share the node of the implementation.
      if (statement.body) {
        const node = this.#graph.nodes.get(id);
        if (node) this.#graph.nodes.delete(id);
      }
      if (this.#graph.nodes.has(id)) this.#own(statement, id);
      else this.#declare(file, name, "function", statement);
    } else if (ts.isClassDeclaration(statement)) {
      this.#declareClass(file, prefix + (statement.name?.text ?? "default"), statement, statement);
    } else if (ts.isInterfaceDeclaration(statement)) {
      this.#declare(file, prefix + statement.name.text, "class", statement);
    } else if (ts.isTypeAliasDeclaration(statement) || ts.isEnumDeclaration(statement)) {
      this.#declare(file, prefix + statement.name.text, "variable", statement);
    } else if (ts.isVariableStatement(statement)) {
      for (const item of statement.declarationList.declarations) {
        const name = ts.isIdentifier(item.name) ? item.name.text : bindingNames(item.name).join(",");
        if (!isRequire(item.initializer)) this.#declareValue(file, prefix + name, item, item.initializer);
      }
    } else if (ts.isExportAssignment(statement)) {
      if (!ts.isIdentifier(unwrap(statement.expression))) {
        this.#declareValue(file, "default", statement, statement.expression);
      }
    } else if (ts.isModuleDeclaration(statement) && statement.body && ts.isModuleBlock(statement.body)) {
      for (const inner of statement.body.statements) {
        this.#declareStatement(file, inner, `${prefix}${statement.name.text}.`);
      }
    } else if (ts.isExpressionStatement(statement)) {
      const value = unwrap(statement.expression);
      if (!ts.isBinaryExpression(value) || value.operatorToken.kind !== ts.SyntaxKind.EqualsToken) return;
      const names = chain(value.left);
      const isExports = names[0] === "exports" || (names[0] === "module" && names[1] === "exports");
      const name = names.slice(names[0] === "module" ? 2 : 1).join(".") || "default";
      const right = unwrap(value.right);
      if (isExports && !ts.isIdentifier(right) && !isRequire(right)) {
        if (name === "default" && ts.isObjectLiteralExpression(right)) {
          // `module.exports = { a, b: () => ... }`: only inline members are new symbols.
          this.#declareMembers(file, "", right);
        } else {
          this.#declareValue(file, name, value, value.right);
        }
      }
    }
  }

  #declareValue(file: string, name: string, node: ts.Node, initializer?: ts.Expression): void {
    const value = initializer && unwrap(initializer);
    const fn = asFunction(value);
    if (fn) {
      this.#declare(file, name, "function", node, fn);
    } else if (value && ts.isClassExpression(value)) {
      this.#declareClass(file, name, node, value);
    } else {
      if (value && ts.isObjectLiteralExpression(value)) this.#declareMembers(file, `${name}.`, value);
      this.#declare(file, name, "variable", node, value);
    }
  }

  #declareMembers(file: string, prefix: string, object: ts.ObjectLiteralExpression): void {
    for (const item of object.properties) {
      const name = keyOf(item);
      if (name === undefined) continue;
      const kind = prefix ? "method" : "function";
      if (ts.isMethodDeclaration(item)) this.#declare(file, prefix + name, kind, item);
      else if (ts.isPropertyAssignment(item)) {
        const fn = asFunction(item.initializer);
        if (fn) this.#declare(file, prefix + name, kind, item, fn);
      }
    }
  }

  #declareClass(file: string, name: string, node: ts.Node, body: ts.ClassLikeDeclaration): void {
    for (const member of body.members) {
      if (ts.isConstructorDeclaration(member)) {
        if (member.body) this.#declare(file, `${name}.constructor`, "method", member);
        continue;
      }
      if (!member.name) continue;
      const label = member.name.getText();
      const fn = ts.isPropertyDeclaration(member) ? asFunction(member.initializer) : undefined;
      if (fn || ts.isMethodDeclaration(member) || ts.isAccessor(member)) {
        this.#declare(file, `${name}.${label}`, "method", member, fn);
      }
    }
    this.#declare(file, name, "class", node);
    this.#own(body, `${file}#${name}:class`);
  }

  // ---- Tests

  /** The names this file uses for `test` and `describe`, including renamed imports. */
  #testNames(file: ts.SourceFile): Set<string> {
    const names = new Set(TEST_FILE.test(file.fileName) ? TEST_NAMES : []);
    for (const statement of file.statements) {
      if (!ts.isImportDeclaration(statement)) continue;
      const bindings = statement.importClause?.namedBindings;
      if (!bindings || !ts.isNamedImports(bindings)) continue;
      for (const item of bindings.elements) {
        if (TEST_NAMES.has((item.propertyName ?? item.name).text)) names.add(item.name.text);
      }
    }
    return names;
  }

  #declareTests(file: string, node: ts.Node, names: Set<string>, title: string, scope: Owner): void {
    ts.forEachChild(node, (child) => {
      const [root = "", ...rest] = ts.isCallExpression(child) ? chain(child.expression) : [];
      const callback = ts.isCallExpression(child)
        ? child.arguments.map((a) => asFunction(a)).find(Boolean)
        : undefined;
      if (!ts.isCallExpression(child) || !callback) {
        if (!ts.isFunctionLike(child)) this.#declareTests(file, child, names, title, scope);
        return;
      }
      const hook = HOOKS.has(root) || (names.has(root) && rest.some((name) => HOOKS.has(name)));
      if (hook) {
        this.#owners.set(key(child), scope);
      } else if (!names.has(root) || rest.some((n) => NOT_TESTS.has(n)) && !isTitled(child)) {
        this.#declareTests(file, child, names, title, scope);
      } else {
        const name = title + testTitle(child.arguments[0]);
        if (root === "describe" || root === "suite" || rest.includes("describe")) {
          const inner: Owner = { ids: [] };
          this.#owners.set(key(child), inner);
          this.#declareTests(file, callback.body, names, `${name} > `, inner);
          scope.ids.push(...inner.ids);
        } else {
          const id = this.#declare(file, name, "test", child);
          scope.ids.push(id);
        }
      }
    });
  }

  // ---- Step 2: Express routes

  #findRouters(node: ts.Node, file: ts.SourceFile): void {
    if (ts.isCallExpression(node) && ts.isPropertyAccessExpression(node.expression)) {
      this.#findRoute(node, node.expression, this.#files.relative(file.fileName));
    }
    ts.forEachChild(node, (child) => { this.#findRouters(child, file); });
  }

  #findRoute(call: ts.CallExpression, callee: ts.PropertyAccessExpression, file: string): void {
    const method = callee.name.text;
    const [first, ...others] = call.arguments;
    if (method === "use") {
      const parent = this.#routerKey(callee.expression);
      if (!parent || !first) return;
      const hasPath = !ts.isFunctionLike(first) && knownPath(this.#text(first)) !== undefined;
      for (const argument of hasPath ? others : call.arguments) {
        const child = this.#routerKey(argument);
        if (child && child !== parent) {
          const prefix = hasPath ? this.#text(first) : "";
          this.#router(child).mounts.push({ parent, prefix });
        }
      }
    } else if (isVerb(method) || method === "all") {
      // `router.route("/x").get(a).post(b)` keeps the path on an inner call.
      let target = callee.expression;
      let route: ts.Expression | undefined;
      while (ts.isCallExpression(target) && ts.isPropertyAccessExpression(target.expression)) {
        if (target.expression.name.text === "route") route = target.arguments[0];
        target = target.expression.expression;
      }
      const where = route ?? (call.arguments.length > 1 ? first : undefined);
      const router = where && this.#routerKey(target);
      if (!router) return;
      this.#router(router).routes.push({
        call, file, path: this.#text(where),
        method: method === "all" ? "ANY" : method.toUpperCase(),
      });
    }
  }

  #router(id: string): Router {
    const router = this.#routers.get(id) ?? { routes: [], mounts: [] };
    this.#routers.set(id, router);
    return router;
  }

  /** Identify an Express app or router by where it is created. */
  #routerKey(node: ts.Expression): string | undefined {
    const value = this.#value(node);
    if (!value || !ts.isCallExpression(value)) return undefined;
    const names = chain(value.expression);
    const last = names.at(-1);
    const root = leftmost(value.expression);
    const from = ts.isIdentifier(root) ? this.#importedFrom(root) : undefined;
    return from === "express" && (last === "Router" || names.length === 1) ? key(value) : undefined;
  }

  /** Follow a name to the expression it was created with. */
  #value(node: ts.Expression, depth = 0): ts.Expression | undefined {
    const value = unwrap(node);
    if (depth > 8) return undefined;
    if (isRequire(value)) {
      const target = this.#project.resolve(value.arguments[0].text, value.getSourceFile().fileName);
      const module = target && this.#project.program.getSourceFile(target);
      const symbol = module ? this.#checker.getSymbolAtLocation(module) : undefined;
      const exported = symbol?.exports?.get(ts.InternalSymbolName.ExportEquals)?.declarations?.[0];
      return exported && ts.isBinaryExpression(exported)
        ? this.#value(exported.right, depth + 1)
        : undefined;
    }
    if (!ts.isIdentifier(value) && !ts.isPropertyAccessExpression(value)) return value;
    const declaration = this.#lookup(ts.isIdentifier(value) ? value : value.name)?.declaration;
    if (!declaration) return undefined;
    if (ts.isBinaryExpression(declaration)) return this.#value(declaration.right, depth + 1);
    if (ts.isExportAssignment(declaration)) return this.#value(declaration.expression, depth + 1);
    return (ts.isVariableDeclaration(declaration) || ts.isPropertyAssignment(declaration)) &&
      declaration.initializer
      ? this.#value(declaration.initializer, depth + 1)
      : undefined;
  }

  #text(node: ts.Expression | undefined): string {
    return text(node, (name) => {
      const value = this.#value(name);
      return value === name ? undefined : value;
    });
  }

  #importedFrom(name: ts.Identifier): string | undefined {
    for (const declaration of this.#checker.getSymbolAtLocation(name)?.declarations ?? []) {
      const specifier = moduleSpecifier(declaration);
      if (specifier && ts.isStringLiteralLike(specifier)) return specifier.text;
    }
    return undefined;
  }

  #declareRoutes(): void {
    const prefixes = (id: string, seen: string[] = []): string[] => {
      const mounts = this.#routers.get(id)?.mounts ?? [];
      if (mounts.length === 0 || seen.includes(id)) return [""];
      return mounts.flatMap((m) => prefixes(m.parent, [...seen, id]).map((p) => p + m.prefix));
    };
    for (const [id, router] of this.#routers) {
      for (const { call, method, path: route, file } of router.routes) {
        const source = call.getSourceFile();
        const hash = hashTokens(call.arguments, source);
        const ids = [...new Set(prefixes(id))].map((prefix) => {
          const full = `${prefix}/${route}`.replace(/\/{2,}/g, "/").replace(/(?<=.)\/$/, "");
          const params = full.replace(/:(\w+)(\([^)]*\))?\??/g, "{$1}");
          return this.#graph.node(file, `${method} ${params}`, "route", call, {
            signature: hash, body: hash,
          });
        });
        // Chained calls contain each other, so own the arguments and not the call.
        call.arguments.forEach((argument) => { this.#own(argument, ...ids); });
      }
    }
  }

  // ---- Step 3: find what each piece of code uses

  #visitFile(file: ts.SourceFile): void {
    this.#imports = new Map();
    for (const statement of file.statements) {
      if (ts.isImportDeclaration(statement) || ts.isExportDeclaration(statement)) {
        this.#noteImport(statement.moduleSpecifier, statement);
        if (ts.isExportDeclaration(statement)) this.#markUsed(statement.moduleSpecifier);
        else this.#checkNames(statement);
      }
    }
    this.#visit(file);
    const from = `${this.#files.relative(file.fileName)}#:module`;
    for (const { node, target, used } of this.#imports.values()) {
      if (!used) this.#graph.edge(from, moduleId(this.#files.relative(target)), "imports", node);
    }
  }

  #noteImport(specifier: ts.Expression | undefined, node: ts.Node): string | undefined {
    if (!specifier || !ts.isStringLiteralLike(specifier)) return undefined;
    const from = node.getSourceFile().fileName;
    const target = this.#project.resolve(specifier.text, from);
    if (target && this.#graph.nodes.has(moduleId(this.#files.relative(target)))) {
      this.#imports.set(specifier, { node, target, used: false });
      return target;
    }
    const plain = specifier.text.replace(/[?#].*$/, "");
    const isLocal = plain.startsWith(".") || this.#project.isAlias(plain);
    // Styles and images are listed as files that aren't analysed, not as broken imports.
    const asset = plain.startsWith(".") && this.#files.has(path.join(path.dirname(from), plain));
    if (isLocal && !asset && !target) this.#report(node, "module not found");
    return undefined;
  }

  /** Report imported names that their module doesn't export. */
  #checkNames(statement: ts.ImportDeclaration): void {
    const bindings = statement.importClause?.namedBindings;
    const module = this.#checker.getSymbolAtLocation(statement.moduleSpecifier);
    if (!bindings || !ts.isNamedImports(bindings) || !this.#imports.has(statement.moduleSpecifier)) return;
    if (!module?.exports?.size || module.exports.has(ts.InternalSymbolName.ExportEquals)) return;
    const names = new Set(this.#checker.getExportsOfModule(module).map((symbol) => symbol.name));
    for (const item of bindings.elements) {
      const symbol = this.#checker.getSymbolAtLocation(item.name);
      const real = symbol && this.#checker.getAliasedSymbol(symbol);
      if (!names.has((item.propertyName ?? item.name).text) && !real?.declarations) {
        this.#report(item, "name not found");
      }
    }
  }

  #markUsed(specifier: ts.Node | undefined): void {
    const use = specifier && this.#imports.get(specifier);
    if (use) use.used = true;
  }

  #visit(node: ts.Node): void {
    if (ts.isImportDeclaration(node) || ts.isExportDeclaration(node)) return;
    if (isPlainExport(node)) return;
    if (ts.isCallExpression(node)) this.#visitCall(node);
    if (ts.isHeritageClause(node)) this.#visitHeritage(node);
    if ((ts.isIdentifier(node) || ts.isPrivateIdentifier(node)) && !isLabel(node)) {
      this.#visitName(node);
    }
    ts.forEachChild(node, (child) => { this.#visit(child); });
  }

  #visitCall(call: ts.CallExpression): void {
    const callee = unwrap(call.expression);
    const isImport = callee.kind === ts.SyntaxKind.ImportKeyword;
    if (isImport || isRequire(call)) {
      const target = this.#noteImport(call.arguments[0], call);
      if (target) {
        const file = this.#files.relative(target);
        const page = `${file}#default:function`;
        // React.lazy(() => import("./Page")) uses the default export.
        if (isImport && this.#graph.nodes.has(page)) {
          this.#connect(call, page, "references");
          this.#markUsed(call.arguments[0]);
        }
      } else if (call.arguments[0] && !ts.isStringLiteralLike(call.arguments[0])) {
        this.#report(call, "dynamic import");
      }
      return;
    }
    if (ts.isElementAccessExpression(callee) && !ts.isStringLiteralLike(callee.argumentExpression)) {
      if (this.#isExternal(callee)) this.#external++;
      else this.#report(call, "dynamic");
    }
    if (this.#isRouteCall(call)) return;
    const names = chain(call.expression);
    const last = names.at(-1);
    if ((last === "goto" || last === "visit") && ts.isPropertyAccessExpression(callee)) {
      const url = knownPath(this.#text(call.arguments[0]));
      if (url) this.#link(call, "visit", "GET", url);
      return;
    }
    if (!this.#isBuiltIn(callee)) {
      const http = httpCall(call, (name) => {
        const value = this.#value(name);
        return value === name ? undefined : value;
      });
      if (http) this.#link(call, "http", http.method, http.path);
      else if (last === "fetch" && names.length === 1) this.#report(call, "unknown URL");
    }
    if (last !== undefined && /^create(Lazy)?(File|Root)Route/.test(last)) this.#visitPage(call, last);
  }

  #isRouteCall(call: ts.CallExpression): boolean {
    const first = call.arguments[0];
    const owner = first && this.#owners.get(key(first));
    return owner?.ids[0]?.endsWith(":route") ?? false;
  }

  #link(node: ts.Node, kind: Link["kind"], method: string, url: string): void {
    const file = this.#files.relative(node.getSourceFile().fileName);
    for (const from of this.#ownerOf(node).ids) {
      this.#links.push({ from, kind, method, path: url, file, line: lineOf(node) });
    }
  }

  #visitHeritage(clause: ts.HeritageClause): void {
    const child = this.#ownerOf(clause).ids[0];
    for (const type of clause.types) {
      const name = unwrap(type.expression);
      const target = ts.isIdentifier(name) || ts.isPropertyAccessExpression(name)
        ? this.#lookup(ts.isIdentifier(name) ? name : name.name)
        : undefined;
      if (!child || !target) continue;
      const parent = this.#ownerOf(target.declaration).ids[0];
      if (!parent) continue;
      this.#connect(clause, parent, "extends", target.via);
      this.#subtypes.set(parent, (this.#subtypes.get(parent) ?? new Set()).add(child));
    }
  }

  #visitName(name: ts.Identifier | ts.PrivateIdentifier): void {
    const called = isCallee(name);
    // `<div>` is an HTML element, not a component.
    if (called && isJsxTag(name) && /^[a-z]/.test(name.text)) return;
    const target = this.#lookup(name);
    if (!target) {
      if (!called) return;
      const access = name.parent;
      if (!ts.isPropertyAccessExpression(access) || this.#isExternal(access.expression)) {
        this.#external++;
      } else {
        this.#unknownCalls.push({ name: name.text, node: access });
      }
      return;
    }
    const { declaration, via } = target;
    const file = declaration.getSourceFile();
    if (!this.#files.has(file.fileName)) {
      if (called) this.#external++;
      return;
    }
    if (ts.isSourceFile(declaration)) return;
    if (called) this.#resolved++;
    const owner = this.#ownerOf(declaration);
    const id = owner.ids[0];
    if (id === undefined || owner === this.#ownerOf(name)) return;
    // A local variable or parameter lives inside its owner and isn't a symbol of its own.
    if (declaration.getSourceFile() === name.getSourceFile() && isLocal(declaration)) return;
    const isType = ts.isPropertySignature(declaration) || ts.isMethodSignature(declaration);
    if (isType && !called) return;
    if (called && (isType || ts.isMethodDeclaration(declaration))) {
      const type = this.#ownerOf(declaration.parent).ids[0];
      if (type?.endsWith(":class")) {
        for (const from of this.#ownerOf(name).ids) {
          this.#typeMembers.push({ from, type, member: name.text, node: name });
        }
      }
    }
    if (id.endsWith(":module")) return;
    const handles = this.#owners.get(key(name))?.ids[0]?.endsWith(":route");
    this.#connect(name, id, handles ? "handles" : called && !isType ? "calls" : "references", via);
  }

  #connect(
    node: ts.Node, to: string, kind: Parameters<Graph["edge"]>[2], via: string[] = [],
  ): void {
    for (const from of this.#ownerOf(node).ids) this.#graph.edge(from, to, kind, node, via);
  }

  /** The closest enclosing piece of code that has a node. */
  #ownerOf(node: ts.Node): Owner {
    for (let current = node; ; current = current.parent) {
      const owner = this.#owners.get(key(current));
      if (owner) return owner;
      // Declarations in TypeScript's own library have no owner.
      if (ts.isSourceFile(current)) return { ids: [] };
    }
  }

  /** Resolve a name to its original definition, noting the barrel files on the way. */
  #lookup(name: ts.Identifier | ts.PrivateIdentifier): Target | undefined {
    const parent = name.parent;
    let symbol = ts.isShorthandPropertyAssignment(parent)
      ? this.#checker.getShorthandAssignmentValueSymbol(parent)
      : this.#checker.getSymbolAtLocation(name);
    if (!symbol) return undefined;
    let start: { file: string; exported: string } | undefined;
    if (symbol.flags & ts.SymbolFlags.Alias) {
      start = this.#importStart(symbol);
      symbol = this.#checker.getAliasedSymbol(symbol);
    } else if (ts.isPropertyAccessExpression(parent) && parent.name === name) {
      // `pricing.getDiscount` through `import * as pricing`, or `Service.read` through a barrel
      const left = unwrap(parent.expression);
      const space = ts.isIdentifier(left) ? this.#checker.getSymbolAtLocation(left) : undefined;
      if (space && space.flags & ts.SymbolFlags.Alias) {
        const from = this.#importStart(space);
        start = from?.exported === "*" ? { file: from.file, exported: name.text } : from;
      }
    }
    const declaration = symbol.valueDeclaration ?? symbol.declarations?.[0];
    if (!declaration) return undefined;
    const target = this.#throughExport(this.#throughBinding(declaration));
    const end = target.getSourceFile().fileName;
    return { declaration: target, via: start ? this.#barrels(start.file, start.exported, end) : [] };
  }

  /** `const { save } = await import("./lib")` or `= api` stands for the property it takes. */
  #throughBinding(declaration: ts.Declaration): ts.Declaration {
    if (!ts.isBindingElement(declaration) || !ts.isVariableDeclaration(declaration.parent.parent) ||
      !ts.isObjectBindingPattern(declaration.parent) || isRequire(declaration.parent.parent.initializer)) {
      return declaration;
    }
    const type = this.#checker.getTypeAtLocation(declaration.parent);
    let symbol = type.getProperty(importedName(declaration));
    if (symbol && symbol.flags & ts.SymbolFlags.Alias) symbol = this.#checker.getAliasedSymbol(symbol);
    const found = symbol?.valueDeclaration ?? symbol?.declarations?.[0];
    return found && this.#files.has(found.getSourceFile().fileName) ? found : declaration;
  }

  /** `module.exports = name` and `exports.a = name` stand for the thing they name. */
  #throughExport(declaration: ts.Declaration, depth = 0): ts.Declaration {
    let value: ts.Expression | undefined;
    if (ts.isExportAssignment(declaration)) value = declaration.expression;
    else if (ts.isShorthandPropertyAssignment(declaration)) value = declaration.name;
    else if (ts.isPropertyAccessExpression(declaration)) {
      // `exports.a = ...` declares the symbol on its left side.
      const assignment = declaration.parent;
      if (ts.isBinaryExpression(assignment)) return this.#throughExport(assignment, depth);
    } else if (ts.isBinaryExpression(declaration)) value = declaration.right;
    const name = value && unwrap(value);
    if (!name || !ts.isIdentifier(name) || depth > 8) return declaration;
    const symbol = ts.isShorthandPropertyAssignment(declaration)
      ? this.#checker.getShorthandAssignmentValueSymbol(declaration)
      : this.#checker.getSymbolAtLocation(name);
    const real = symbol && symbol.flags & ts.SymbolFlags.Alias
      ? this.#checker.getAliasedSymbol(symbol)
      : symbol;
    const next = real?.valueDeclaration ?? real?.declarations?.[0];
    return next && next !== declaration ? this.#throughExport(next, depth + 1) : declaration;
  }

  #importStart(symbol: ts.Symbol): { file: string; exported: string } | undefined {
    const declaration = symbol.declarations?.[0];
    const specifier = declaration && moduleSpecifier(declaration);
    if (!declaration || !specifier || !ts.isStringLiteralLike(specifier)) return undefined;
    this.#markUsed(specifier);
    const file = this.#project.resolve(specifier.text, declaration.getSourceFile().fileName);
    return file === undefined ? undefined : { file, exported: importedName(declaration) };
  }

  /** The files that only pass a name on, between the import and the definition. */
  #barrels(file: string, name: string, end: string, seen: string[] = []): string[] {
    if (file === end || seen.includes(file)) return [];
    const source = this.#project.program.getSourceFile(file);
    const path = [this.#files.relative(file)];
    for (const statement of source?.statements ?? []) {
      let specifier: ts.Expression | undefined;
      let next = name;
      if (ts.isExportDeclaration(statement)) {
        const clause = statement.exportClause;
        if (clause && ts.isNamedExports(clause)) {
          const item = clause.elements.find((e) => e.name.text === name);
          if (!item) continue;
          next = (item.propertyName ?? item.name).text;
          specifier = statement.moduleSpecifier;
          if (!specifier) {
            const symbol = this.#checker.getExportSpecifierLocalTargetSymbol(item);
            const from = symbol && symbol.flags & ts.SymbolFlags.Alias
              ? this.#importStart(symbol)
              : undefined;
            return from ? [...path, ...this.#barrels(from.file, from.exported, end, [...seen, file])] : path;
          }
        } else if (clause) {
          if (clause.name.text !== name) continue;
          specifier = statement.moduleSpecifier;
          next = "*";
        } else {
          specifier = statement.moduleSpecifier;
          const symbol = specifier && this.#checker.getSymbolAtLocation(specifier);
          const names = symbol ? this.#checker.getExportsOfModule(symbol).map((e) => e.name) : [];
          if (!names.includes(name)) continue;
        }
      } else {
        continue;
      }
      if (specifier && ts.isStringLiteralLike(specifier)) {
        const target = this.#project.resolve(specifier.text, file);
        if (target) return [...path, ...this.#barrels(target, next, end, [...seen, file])];
      }
    }
    return path;
  }

  /** True when a value starts at an imported package or a built-in, not in this repository. */
  #isExternal(node: ts.Expression): boolean {
    const root = leftmost(node);
    if (!ts.isIdentifier(root)) return ts.isLiteralExpression(root) || ts.isArrayLiteralExpression(root);
    const from = this.#importedFrom(root);
    if (from !== undefined) {
      return this.#project.resolve(from, root.getSourceFile().fileName) === undefined &&
        !from.startsWith(".") && !this.#project.isAlias(from);
    }
    const symbol = this.#checker.getSymbolAtLocation(root);
    const declaration = symbol?.declarations?.[0];
    return !declaration || !this.#files.has(declaration.getSourceFile().fileName);
  }

  /** True for methods of built-in objects, so `map.get("/x")` isn't taken for a request. */
  #isBuiltIn(callee: ts.Expression): boolean {
    if (!ts.isPropertyAccessExpression(callee)) return false;
    const declaration = this.#checker.getSymbolAtLocation(callee.name)?.declarations?.[0];
    return declaration !== undefined && !this.#files.has(declaration.getSourceFile().fileName);
  }

  #report(node: ts.Node, reason: string): void {
    this.#unresolved.push({
      file: this.#files.relative(node.getSourceFile().fileName),
      line: lineOf(node),
      text: node.getText(),
      reason,
    });
  }

  // ---- Step 4: links that need the whole repository

  /** TanStack Router: createFileRoute("/items")({ component: Items }) */
  #visitPage(call: ts.CallExpression, creator: string): void {
    const isRoot = creator.includes("Root");
    if (!isRoot && call.arguments.length !== 1) return;
    let outer = call;
    while (ts.isCallExpression(outer.parent) && outer.parent.expression === outer) outer = outer.parent;
    const argument = outer.arguments[0] && unwrap(outer.arguments[0]);
    if (outer === call && !isRoot) return;
    const route = isRoot ? "" : this.#text(call.arguments[0]);
    const file = this.#files.relative(call.getSourceFile().fileName);
    const component = argument && ts.isObjectLiteralExpression(argument)
      ? property(argument, "component")
      : undefined;
    const target = component && ts.isIdentifier(component) ? this.#lookup(component) : undefined;
    const componentId = target ? this.#ownerOf(target.declaration).ids[0] : this.#ownerOf(call).ids[0];
    // A layout such as "/_layout" has no URL of its own.
    const isPage = !isRoot && !/\/_[^/]*$/.test(route);
    const id = !isPage ? "" : this.#graph.node(file, pagePath(route), "page", outer);
    this.#pages.push({
      id, route, root: isRoot, ...(componentId === undefined ? {} : { component: componentId }),
    });
    const routeVariable = this.#ownerOf(call).ids[0];
    if (id && routeVariable) this.#graph.edge(id, routeVariable, "references", call);
    if (id) this.#pageNodes.set(id, call);
  }

  readonly #pageNodes = new Map<string, ts.Node>();

  /** A page shows its own component inside those of its parent routes. */
  #connectPages(): void {
    for (const page of this.#pages) {
      const at = this.#pageNodes.get(page.id);
      if (!at) continue;
      for (const parent of this.#pages) {
        const applies = parent === page || parent.root ||
          (parent.route !== "" && page.route.startsWith(`${parent.route.replace(/\/$/, "")}/`) &&
            !parent.route.endsWith("/"));
        if (applies && parent.component) this.#graph.edge(page.id, parent.component, "renders", at);
      }
    }
  }

  /** A call to an interface or base method may reach any implementation. */
  #connectImplementations(): void {
    for (const { from, type, member, node } of this.#typeMembers) {
      const seen = new Set([type]);
      const queue = [type];
      for (let current = queue.pop(); current !== undefined; current = queue.pop()) {
        for (const child of this.#subtypes.get(current) ?? []) {
          if (seen.has(child)) continue;
          seen.add(child);
          queue.push(child);
          const method = child.replace(/:class$/, `.${member}:method`);
          if (this.#graph.nodes.has(method)) this.#graph.edge(from, method, "may_call", node);
        }
      }
    }
  }

  /** If no code here defines a method with that name, the call must go to a library. */
  #settleUnknownCalls(): void {
    for (const { name, node } of this.#unknownCalls) {
      if (this.#memberNames.has(name)) this.#report(node, "unknown type");
      else this.#external++;
    }
  }
}

/** Positions are the same in every program, so this works across projects. */
function key(node: ts.Node): string {
  const file = node.getSourceFile();
  return `${file.fileName}:${String(node.getStart(file))}:${String(node.end)}:${String(node.kind)}`;
}

/** `export default name`, `module.exports = { a, b }`: passes symbols on without using them. */
function isPlainExport(node: ts.Node): boolean {
  if (ts.isExportAssignment(node)) return ts.isIdentifier(unwrap(node.expression));
  if (!ts.isExpressionStatement(node)) return false;
  const value = unwrap(node.expression);
  if (!ts.isBinaryExpression(value) || !["module", "exports"].includes(chain(value.left)[0] ?? "")) {
    return false;
  }
  const right = unwrap(value.right);
  return ts.isIdentifier(right) || (ts.isObjectLiteralExpression(right) && right.properties.every(
    (p) => ts.isShorthandPropertyAssignment(p) ||
      (ts.isPropertyAssignment(p) && ts.isIdentifier(unwrap(p.initializer))),
  ));
}

function moduleId(file: string): string {
  return `${file}#:module`;
}

type RequireCall = ts.CallExpression & { arguments: readonly [ts.StringLiteralLike] };

function isRequire(node: ts.Expression | undefined): node is RequireCall {
  return node !== undefined && ts.isCallExpression(node) && ts.isIdentifier(node.expression) &&
    node.expression.text === "require" && node.arguments[0] !== undefined &&
    ts.isStringLiteralLike(node.arguments[0]);
}

/** The `"./x"` of the import, re-export or require that a declaration belongs to. */
function moduleSpecifier(declaration: ts.Declaration): ts.Expression | undefined {
  for (let node: ts.Node = declaration; !ts.isSourceFile(node); node = node.parent) {
    if (ts.isImportDeclaration(node) || ts.isExportDeclaration(node)) return node.moduleSpecifier;
    if (ts.isImportEqualsDeclaration(node)) {
      return ts.isExternalModuleReference(node.moduleReference)
        ? node.moduleReference.expression
        : undefined;
    }
    if (ts.isVariableDeclaration(node)) {
      return isRequire(node.initializer) ? node.initializer.arguments[0] : undefined;
    }
    if (ts.isStatement(node)) return undefined;
  }
  return undefined;
}

function importedName(declaration: ts.Declaration): string {
  if (ts.isImportSpecifier(declaration) || ts.isExportSpecifier(declaration)) {
    return (declaration.propertyName ?? declaration.name).text;
  }
  if (ts.isBindingElement(declaration)) {
    const name = declaration.propertyName ?? declaration.name;
    return ts.isIdentifier(name) ? name.text : "*";
  }
  return ts.isImportClause(declaration) ? "default" : "*";
}

function bindingNames(pattern: ts.BindingPattern): string[] {
  return pattern.elements.flatMap((element) => {
    if (!ts.isBindingElement(element)) return [];
    return ts.isIdentifier(element.name) ? [element.name.text] : bindingNames(element.name);
  });
}

/** True for a parameter, or a variable declared inside a function. */
function isLocal(declaration: ts.Declaration): boolean {
  for (let node: ts.Node = declaration; !ts.isSourceFile(node); node = node.parent) {
    if (ts.isParameter(node)) return true;
    if (ts.isVariableDeclaration(node) || ts.isFunctionDeclaration(node)) {
      const block = ts.isFunctionDeclaration(node) ? node.parent : node.parent.parent.parent;
      return !ts.isSourceFile(block) && !ts.isModuleBlock(block);
    }
  }
  return false;
}

function isJsxTag(name: ts.Node): boolean {
  const parent = name.parent;
  return (ts.isJsxOpeningElement(parent) || ts.isJsxSelfClosingElement(parent)) &&
    parent.tagName === name;
}

function isTitled(call: ts.CallExpression): boolean {
  const first = call.arguments[0];
  return first !== undefined && (ts.isStringLiteralLike(first) || ts.isTemplateExpression(first));
}

function testTitle(node: ts.Expression | undefined): string {
  if (!node) return "unnamed";
  const title = text(node, () => undefined).replace(/\s+/g, " ").trim();
  return title === "{}" || title === "" ? "unnamed" : title;
}

/** Turn a TanStack route ID into its URL: "/_layout/items_/$id" becomes "/items/{id}". */
function pagePath(route: string): string {
  const parts = route.split("/").filter((part) => part && !part.startsWith("_") && !/^\(.*\)$/.test(part));
  return `/${parts.map((part) => part.replace(/_$/, "").replace(/^\$(.*)$/, (_, n: string) => `{${n || "rest"}}`)).join("/")}`;
}
