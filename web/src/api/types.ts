import type { components } from './schema';

type Schemas = components['schemas'];

export type DiagramType = 'UML' | 'ERD';
export type ShareRole = Schemas['CreateShareRequest']['role'];

// The API validates the two arrays. Their entries and any other fields can come from another client.
export interface DiagramData {
  nodes: unknown[];
  edges: unknown[];
  [key: string]: unknown;
}

// The spec leaves some response properties optional. Check the ones the UI needs at the boundary.
export function requireFields<T extends object, K extends keyof T>(data: T | undefined, ...keys: K[]) {
  if (!data || keys.some((key) => data[key] == null)) {
    throw new Error('The API response is missing required data.');
  }
  return data as T & { [Key in K]-?: NonNullable<T[Key]> };
}

function readDiagramData(data: unknown): DiagramData {
  if (typeof data === 'object' && data !== null && 'nodes' in data && 'edges' in data
    && Array.isArray(data.nodes) && Array.isArray(data.edges)) {
    return { ...data, nodes: data.nodes, edges: data.edges };
  }
  throw new Error('The API returned invalid diagram data.');
}

export function readTokens(data: Schemas['TokenResponse'] | undefined) {
  return requireFields(data, 'accessToken', 'refreshToken');
}

export function readUser(data: Schemas['UserResponse'] | undefined) {
  return requireFields(data, 'id', 'username', 'email', 'createdAt');
}

export function readDiagram(data: Schemas['DiagramResponse'] | undefined) {
  const diagram = requireFields(data, 'id', 'title', 'version', 'isPublic', 'ownerId');
  const { diagramType } = diagram;
  if (diagramType !== 'ERD' && diagramType !== 'UML') {
    throw new Error('The API returned an unsupported diagram type.');
  }
  return { ...diagram, diagramType, data: readDiagramData(diagram.data) } satisfies {
    diagramType: DiagramType;
    data: DiagramData;
  };
}

function readDiagramSummary(data: Schemas['DiagramSummaryResponse']) {
  return requireFields(data, 'id', 'title', 'diagramType', 'isPublic', 'updatedAt');
}

export function readDiagramPage(data: Schemas['PageResponseDiagramSummaryResponse'] | undefined) {
  const page = requireFields(data, 'content', 'page', 'totalPages');
  return { ...page, content: page.content.map(readDiagramSummary) };
}

export function readShareRole(role: string | undefined): ShareRole {
  if (role === 'view' || role === 'edit') return role;
  throw new Error('The API returned an unsupported sharing role.');
}

export function readShare(data: Schemas['ShareResponse']) {
  return { ...requireFields(data, 'id', 'shareToken'), role: readShareRole(data.role) };
}

export function readVersionSummary(data: Schemas['DiagramVersionSummaryResponse']) {
  return requireFields(data, 'id', 'versionNumber', 'createdAt');
}

export function readVersion(data: Schemas['DiagramVersionResponse'] | undefined) {
  const version = requireFields(data, 'versionNumber');
  return { ...version, data: readDiagramData(version.data) };
}

export type TokenResponse = ReturnType<typeof readTokens>;
export type UserResponse = ReturnType<typeof readUser>;
export type Diagram = ReturnType<typeof readDiagram>;
export type DiagramSummary = ReturnType<typeof readDiagramSummary>;
export type DiagramPageData = ReturnType<typeof readDiagramPage>;
export type Share = ReturnType<typeof readShare>;
export type VersionSummary = ReturnType<typeof readVersionSummary>;
export type Version = ReturnType<typeof readVersion>;
