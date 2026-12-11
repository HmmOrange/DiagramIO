import { useEffect, useState } from 'react';
import { api, errorMessage } from '../api/client';
import { readDiagramPage, type DiagramPageData } from '../api/types';
import DiagramTable from '../components/DiagramTable';

export default function PublicDiagramsPage() {
  const [pageNumber, setPageNumber] = useState(0);
  const [page, setPage] = useState<DiagramPageData | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.GET('/diagrams/public', { params: { query: { page: pageNumber, size: 20 } } })
      .then(({ data }) => {
        setPage(readDiagramPage(data));
        setError(null);
      })
      .catch((e) => setError(errorMessage(e)));
  }, [pageNumber]);

  return (
    <div className="page">
      <h1>Public diagrams</h1>
      {error && <p className="error">{error}</p>}
      {page && <DiagramTable page={page} onPageChange={setPageNumber} />}
    </div>
  );
}
