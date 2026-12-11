import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react';
import { Background, ReactFlow } from '@xyflow/react';
import { api, errorMessage, shareHeaders } from '../api/client';
import { readVersion, readVersionSummary, type DiagramType, type Version, type VersionSummary } from '../api/types';
import { nodeTypes } from '../editor/BoxNode';
import { toFlow } from '../editor/convert';

const PAGE_SIZE = 50;

interface Props {
  diagramId: string;
  diagramType: DiagramType;
  shareToken?: string;
  canEdit: boolean;
  currentVersion: number;
  dirty: boolean;
  onRestored: () => void;
}

export default function VersionsPanel({
  diagramId,
  diagramType,
  shareToken,
  canEdit,
  currentVersion,
  dirty,
  onRestored,
}: Props) {
  const [versions, setVersions] = useState<VersionSummary[]>([]);
  const [note, setNote] = useState('');
  const [preview, setPreview] = useState<Version | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [nextPage, setNextPage] = useState<number | null>(0);
  const [loadingPage, setLoadingPage] = useState(true);
  const [pageError, setPageError] = useState<string | null>(null);
  const activeRequest = useRef<symbol | null>(null);

  const loadPage = useCallback(async (page: number) => {
    if (page > 0 && activeRequest.current !== null) return;
    const request = Symbol();
    activeRequest.current = request;
    setLoadingPage(true);
    setPageError(null);
    if (page === 0) {
      setVersions([]);
      setNextPage(0);
    }
    try {
      const { data } = await api.GET('/diagrams/{id}/versions', {
        params: { path: { id: diagramId }, query: { page, size: PAGE_SIZE } },
        headers: shareHeaders(shareToken),
      });
      if (activeRequest.current !== request) return;
      if (!data) throw new Error('The API response is missing the version list.');
      const result = data.map(readVersionSummary);
      setVersions((current) => {
        if (page === 0) return result;
        // A snapshot created elsewhere can shift the offsets between requests.
        const loadedIds = new Set(current.map((version) => version.id));
        return [...current, ...result.filter((version) => !loadedIds.has(version.id))];
      });
      setNextPage(result.length === PAGE_SIZE ? page + 1 : null);
    } catch (e) {
      if (activeRequest.current === request) setPageError(errorMessage(e));
    } finally {
      if (activeRequest.current === request) {
        activeRequest.current = null;
        setLoadingPage(false);
      }
    }
  }, [diagramId, shareToken]);

  useEffect(() => {
    void loadPage(0);
    return () => {
      activeRequest.current = null;
    };
  }, [loadPage]);

  const handleCreate = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.POST('/diagrams/{id}/versions', {
        params: { path: { id: diagramId } }, headers: shareHeaders(shareToken),
        body: { note: note.trim() || undefined, version: currentVersion },
      });
      setNote('');
      await loadPage(0);
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  const handleView = async (versionId: string) => {
    try {
      const { data } = await api.GET('/diagrams/{id}/versions/{version_id}', {
        params: { path: { id: diagramId, version_id: versionId } }, headers: shareHeaders(shareToken),
      });
      setPreview(readVersion(data));
    } catch (e) {
      setError(errorMessage(e));
    }
  };

  const handleRestore = async (version: VersionSummary) => {
    const warning = dirty ? ' Your unsaved changes will be lost.' : '';
    if (!confirm(`Restore version ${version.versionNumber}? The current state is saved as a backup version first.${warning}`)) {
      return;
    }
    try {
      await api.POST('/diagrams/{id}/versions/{version_id}/restore', {
        params: { path: { id: diagramId, version_id: version.id } }, headers: shareHeaders(shareToken),
      });
      onRestored();
    } catch (e) {
      setError(errorMessage(e));
    }
  };

  return (
    <section>
      <h2>Versions</h2>
      {canEdit && (
        <form className="form" onSubmit={handleCreate}>
          <input placeholder="Note" value={note} maxLength={255} onChange={(e) => setNote(e.target.value)} />
          <button type="submit" disabled={busy || dirty || loadingPage}>
            Save version
          </button>
          {dirty && <p>Save your changes before saving a version.</p>}
        </form>
      )}
      {error && <p className="error">{error}</p>}
      {pageError && <p className="error" role="alert">{pageError}</p>}
      {loadingPage && nextPage === 0 && <p role="status">Loading versions…</p>}
      {nextPage === null && versions.length === 0 && <p>No versions.</p>}
      {versions.length > 0 && (
        <ul className="list">
          {versions.map((version) => (
            <li key={version.id}>
              <div>
                <strong>v{version.versionNumber}</strong> {version.note}
              </div>
              <div className="muted">{new Date(version.createdAt).toLocaleString()}</div>
              <div className="row">
                <button type="button" onClick={() => handleView(version.id)}>
                  View
                </button>
                {canEdit && (
                  <button type="button" onClick={() => handleRestore(version)}>
                    Restore
                  </button>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
      {nextPage !== null && (nextPage > 0 || pageError) && (
        <button type="button" disabled={busy || loadingPage} onClick={() => void loadPage(nextPage)}>
          {loadingPage ? 'Loading versions…' : pageError ? 'Retry loading versions' : 'Load older versions'}
        </button>
      )}

      {preview && (
        <div className="modal" onClick={() => setPreview(null)}>
          <div className="modal-content" onClick={(e) => e.stopPropagation()}>
            <div className="toolbar">
              <h2>
                Version {preview.versionNumber}
                {preview.note ? `: ${preview.note}` : ''}
              </h2>
              <button type="button" onClick={() => setPreview(null)}>
                Close
              </button>
            </div>
            <div className="canvas">
              <ReactFlow
                {...toFlow(preview.data, diagramType)}
                nodeTypes={nodeTypes}
                nodesDraggable={false}
                nodesConnectable={false}
                elementsSelectable={false}
                fitView
              >
                <Background />
              </ReactFlow>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
