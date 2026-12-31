import path from "node:path/posix";
import { readFileSync } from "node:fs";
import ts from "typescript";

import type { Request } from "./document.ts";

export const CODE_FILE = /\.(?:[cm]?[jt]s|[jt]sx)$/;
/* eslint-disable @typescript-eslint/no-deprecated -- analysed projects may still use baseUrl */
const LIBRARY = path.dirname(slashes(ts.getDefaultLibFilePath({})));

/** TypeScript's own declarations are large and never change, so they are parsed only once. */
const libraryFiles = new Map<string, ts.SourceFile>();

export function slashes(file: string): string {
  return file.replaceAll("\\", "/");
}

function clean(file: string): string {
  return path.normalize(slashes(file)).replace(/\/$/, "");
}

export interface Project {
  program: ts.Program;
  /** The files this project is responsible for. Each file belongs to one project. */
  own: ts.SourceFile[];
  resolve: (specifier: string, from: string) => string | undefined;
  isAlias: (specifier: string) => boolean;
}

/** File access limited to the listed files and TypeScript's own library. */
export class Files {
  readonly root: string;
  readonly #known: Set<string>;
  readonly #folders = new Set<string>();

  constructor(request: Request) {
    this.root = slashes(request.root).replace(/\/$/, "");
    this.#known = new Set(request.files.map((file) => `${this.root}/${file}`));
    for (const file of this.#known) {
      let folder = path.dirname(file);
      while (folder.length >= this.root.length && !this.#folders.has(folder)) {
        this.#folders.add(folder);
        folder = path.dirname(folder);
      }
    }
  }

  has = (file: string): boolean => this.#known.has(clean(file));

  hasFolder = (folder: string): boolean => this.#folders.has(clean(folder));

  exists = (file: string): boolean => this.has(file) || slashes(file).startsWith(`${LIBRARY}/`);

  read = (file: string): string | undefined => {
    if (!this.exists(file)) return undefined;
    try {
      return readFileSync(file, "utf8").replace(/^\uFEFF/, "");
    } catch {
      return undefined;
    }
  };

  relative = (file: string): string => slashes(file).slice(this.root.length + 1);

  list = (): string[] => [...this.#known].sort();
}

/** Load the repository's code, giving each file the settings of its nearest tsconfig. */
export function loadProjects(request: Request, files: Files): Project[] {
  const bundler = bundlerAliases(files);
  const groups = new Map<string, { config: string; paths: Paths; own: string[] }>();
  const configs = new Map<string, ts.ParsedCommandLine>();
  const code = files.list().filter((file) => CODE_FILE.test(file));
  for (const file of code) {
    const config = configFor(file, files, configs);
    let folder = path.dirname(file);
    while (folder.length > files.root.length && !bundler.has(folder)) folder = path.dirname(folder);
    const group = groups.get(`${config}\n${folder}`) ??
      { config, paths: bundler.get(folder) ?? {}, own: [] };
    group.own.push(file);
    groups.set(`${config}\n${folder}`, group);
  }
  return [...groups.values()].map(({ config, paths, own }) => {
    const options: ts.CompilerOptions = {
      module: ts.ModuleKind.ESNext,
      jsx: ts.JsxEmit.Preserve,
      ...configs.get(config)?.options,
      target: ts.ScriptTarget.ES2024,
      allowJs: true,
      checkJs: false,
      noEmit: true,
      // Type packages live in node_modules, which is never installed here.
      types: [],
    };
    // Bundler rules resolve everything the older modes do, and imports without extensions.
    options.moduleResolution = ts.ModuleResolutionKind.Bundler;
    if (options.module !== undefined && options.module < ts.ModuleKind.ES2015) {
      options.module = ts.ModuleKind.ESNext;
    }
    delete options.lib;
    options.paths = mergePaths(request, files, config, options, paths);
    delete options.baseUrl;
    return createProject(own, options, files);
  });
}

function createProject(own: string[], options: ts.CompilerOptions, files: Files): Project {
  const host: ts.CompilerHost = {
    fileExists: files.exists,
    readFile: files.read,
    directoryExists: (folder) => files.hasFolder(folder) || slashes(folder).startsWith(LIBRARY),
    getDirectories: () => [],
    getSourceFile: (name, languageVersion) => {
      const known = libraryFiles.get(name);
      if (known) return known;
      const text = files.read(name);
      if (text === undefined) return undefined;
      const source = ts.createSourceFile(name, text, languageVersion, true);
      if (!files.has(name)) libraryFiles.set(name, source);
      return source;
    },
    getDefaultLibFileName: (o) => `${LIBRARY}/${ts.getDefaultLibFileName(o)}`,
    writeFile: () => undefined,
    getCurrentDirectory: () => files.root,
    getCanonicalFileName: (name) => name,
    useCaseSensitiveFileNames: () => true,
    getNewLine: () => "\n",
  };
  const program = ts.createProgram(own, options, host);
  const cache = ts.createModuleResolutionCache(files.root, (name) => name, options);
  const patterns = Object.keys(options.paths ?? {}).filter((pattern) => pattern !== "*");
  return {
    program,
    own: own.flatMap((file) => program.getSourceFile(file) ?? []),
    resolve: (specifier, from) => {
      const found = ts.resolveModuleName(specifier, from, options, host, cache).resolvedModule;
      return found && files.has(found.resolvedFileName) ? found.resolvedFileName : undefined;
    },
    isAlias: (specifier) =>
      patterns.some((pattern) => {
        const [before = "", after] = pattern.split("*");
        return after === undefined
          ? specifier === pattern
          : specifier.startsWith(before) && specifier.endsWith(after);
      }),
  };
}

function configFor(
  file: string,
  files: Files,
  configs: Map<string, ts.ParsedCommandLine>,
): string {
  let folder = path.dirname(file);
  while (folder.length >= files.root.length) {
    for (const name of ["tsconfig.json", "jsconfig.json"]) {
      const config = `${folder}/${name}`;
      if (files.has(config)) return owningConfig(config, file, files, configs, new Set());
    }
    folder = path.dirname(folder);
  }
  return "";
}

/** A config that only points to other projects gives way to the one that includes the file. */
function owningConfig(
  config: string,
  file: string,
  files: Files,
  configs: Map<string, ts.ParsedCommandLine>,
  seen: Set<string>,
): string {
  seen.add(config);
  const parsed = parseConfig(config, files, configs);
  if (parsed.fileNames.includes(file)) return config;
  for (const reference of parsed.projectReferences ?? []) {
    let target = path.normalize(slashes(reference.path));
    if (!target.endsWith(".json")) target += "/tsconfig.json";
    if (!files.has(target) || seen.has(target)) continue;
    const owner = owningConfig(target, file, files, configs, seen);
    if (configs.get(owner)?.fileNames.includes(file)) return owner;
  }
  return config;
}

function parseConfig(
  config: string,
  files: Files,
  configs: Map<string, ts.ParsedCommandLine>,
): ts.ParsedCommandLine {
  const known = configs.get(config);
  if (known) return known;
  const host: ts.ParseConfigHost = {
    useCaseSensitiveFileNames: true,
    fileExists: files.has,
    readFile: files.read,
    readDirectory: (root, extensions, excludes, includes) => {
      const inside = files.list().filter((file) => file.startsWith(`${slashes(root)}/`));
      return matchFiles(inside, slashes(root), extensions, excludes ?? [], includes);
    },
  };
  const json = ts.readConfigFile(config, files.read).config as unknown;
  const parsed = ts.parseJsonConfigFileContent(
    json ?? {}, host, path.dirname(config), { allowJs: true }, config,
  );
  configs.set(config, parsed);
  return parsed;
}

function matchFiles(
  candidates: string[],
  root: string,
  extensions: readonly string[],
  excludes: readonly string[],
  includes: readonly string[],
): string[] {
  const matches = (file: string, pattern: string): boolean => {
    const absolute = path.normalize(pattern.startsWith("/") || /^\w:/.test(pattern)
      ? pattern
      : `${root}/${pattern}`).replace(/\/$/, "");
    return path.matchesGlob(file, absolute) || path.matchesGlob(file, `${absolute}/**`);
  };
  return candidates.filter(
    (file) =>
      extensions.some((extension) => file.endsWith(extension)) &&
      includes.some((pattern) => matches(file, pattern)) &&
      !excludes.some((pattern) => matches(file, pattern)),
  );
}

type Paths = Record<string, string[]>;

/** Combine aliases. The repository's own settings win, then tsconfig, then the bundler. */
function mergePaths(
  request: Request,
  files: Files,
  config: string,
  options: ts.CompilerOptions,
  bundler: Paths,
): Paths {
  const folder = config ? path.dirname(config) : files.root;
  const base = slashes(options.baseUrl ?? (options.pathsBasePath as string | undefined) ?? folder);
  const merged: Paths = { ...bundler };
  if (options.baseUrl) merged["*"] = [`${base}/*`];
  for (const [pattern, targets] of Object.entries(options.paths ?? {})) {
    merged[pattern] = targets.map((target) => join(base, target));
  }
  for (const [pattern, target] of Object.entries(request.aliases)) {
    merged[pattern] = [join(files.root, target)];
  }
  return merged;
}

/** Read simple aliases from Vite and Webpack configs as text. The configs are never run. */
function bundlerAliases(files: Files): Map<string, Paths> {
  const result = new Map<string, Paths>();
  for (const file of files.list()) {
    if (!/^(vite|vitest|webpack)\.config\.[cm]?[jt]s$/.test(path.basename(file))) continue;
    const folder = path.dirname(file);
    const paths: Paths = {};
    const add = (key: string | undefined, value: ts.Expression): void => {
      const target = aliasTarget(value);
      if (!key || target === undefined) return;
      const name = key.replace(/\$$/, "").replace(/\/$/, "");
      paths[name] = [join(folder, target)];
      if (!key.endsWith("$")) paths[`${name}/*`] = [`${join(folder, target)}/*`];
    };
    const visit = (node: ts.Node): void => {
      if (ts.isPropertyAssignment(node) && keyOf(node) === "alias") {
        if (ts.isObjectLiteralExpression(node.initializer)) {
          for (const item of node.initializer.properties) {
            if (ts.isPropertyAssignment(item)) add(keyOf(item), item.initializer);
          }
        } else if (ts.isArrayLiteralExpression(node.initializer)) {
          for (const item of node.initializer.elements) {
            if (!ts.isObjectLiteralExpression(item)) continue;
            const find = property(item, "find");
            const replacement = property(item, "replacement");
            if (find && ts.isStringLiteralLike(find) && replacement) add(find.text, replacement);
          }
        }
      }
      ts.forEachChild(node, visit);
    };
    visit(ts.createSourceFile(file, files.read(file) ?? "", ts.ScriptTarget.Latest, true));
    result.set(folder, { ...result.get(folder), ...paths });
  }
  return result;
}

/** Handles "./src", join(__dirname, "src") and fileURLToPath(new URL("./src", ...)). */
function aliasTarget(value: ts.Expression): string | undefined {
  const parts: string[] = [];
  let simple = true as boolean;
  const visit = (node: ts.Node): void => {
    if (ts.isStringLiteralLike(node)) parts.push(node.text);
    else if (ts.isTemplateExpression(node) || ts.isConditionalExpression(node)) simple = false;
    else ts.forEachChild(node, visit);
  };
  visit(value);
  // A leading slash means the project folder in Vite configs, not the root of the disk.
  return simple && parts.length > 0 ? parts.join("/").replace(/^\/+/, "") || "." : undefined;
}

export function keyOf(node: ts.ObjectLiteralElementLike): string | undefined {
  if (ts.isSpreadAssignment(node)) return undefined;
  const name = node.name;
  return ts.isIdentifier(name) || ts.isStringLiteralLike(name) ? name.text : undefined;
}

export function property(
  object: ts.ObjectLiteralExpression,
  name: string,
): ts.Expression | undefined {
  for (const item of object.properties) {
    if (keyOf(item) !== name) continue;
    if (ts.isPropertyAssignment(item)) return item.initializer;
    if (ts.isShorthandPropertyAssignment(item)) return item.name;
  }
  return undefined;
}

/** Like path.resolve, which would treat "D:/code" as relative here. */
function join(base: string, target: string): string {
  const clean = slashes(target);
  return /^(?:\/|\w:\/)/.test(clean) ? path.normalize(clean) : path.join(base, clean);
}
