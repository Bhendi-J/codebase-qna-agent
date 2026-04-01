import { useMemo, useState } from 'react'

const API_BASE = import.meta.env.VITE_API_BASE || 'http://localhost:5000'

function App() {
  const [repoUrl, setRepoUrl] = useState('')
  const [repoId, setRepoId] = useState('')
  const [indexedChunks, setIndexedChunks] = useState(0)
  const [question, setQuestion] = useState('')
  const [answer, setAnswer] = useState('')
  const [sources, setSources] = useState([])
  const [isIndexing, setIsIndexing] = useState(false)
  const [isAsking, setIsAsking] = useState(false)
  const [error, setError] = useState('')

  const canAsk = useMemo(() => repoId.trim().length > 0 && indexedChunks > 0, [repoId, indexedChunks])

  async function handleIndexRepo() {
    if (!repoUrl.trim()) {
      setError('repo_url is required')
      return
    }

    setIsIndexing(true)
    setError('')

    try {
      const response = await fetch(`${API_BASE}/index`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ repo_url: repoUrl.trim() }),
      })

      const data = await response.json()
      if (!response.ok) {
        throw new Error(data.error || `Request failed with status ${response.status}`)
      }

      const chunks = Number(data.chunks_indexed || 0)
      setRepoId(data.repo_id || '')
      setIndexedChunks(chunks)
      setAnswer('')
      setSources([])

      if (chunks === 0) {
        setError('Indexed 0 Python chunks. Choose a repository with Python classes/functions before asking.')
      }
    } catch (err) {
      setError(err.message || 'Failed to index repository')
    } finally {
      setIsIndexing(false)
    }
  }

  async function handleAsk() {
    if (!question.trim()) {
      setError('question is required')
      return
    }

    setIsAsking(true)
    setError('')

    try {
      const response = await fetch(`${API_BASE}/query`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ repo_id: repoId, question: question.trim() }),
      })

      const data = await response.json()
      if (!response.ok) {
        throw new Error(data.error || `Request failed with status ${response.status}`)
      }

      setAnswer(data.answer || '')
      setSources(data.sources || [])
    } catch (err) {
      setError(err.message || 'Failed to query repository')
    } finally {
      setIsAsking(false)
    }
  }

  return (
    <main className="page">
      <section className="panel">
        <h1>Codebase Q&A Agent</h1>
        <p className="subtitle">Index any public GitHub repo and ask implementation-specific questions.</p>

        <div className="block">
          <h2>1. Index Repository</h2>
          <input
            className="input"
            value={repoUrl}
            onChange={(event) => setRepoUrl(event.target.value)}
            placeholder="https://github.com/pallets/flask"
          />
          <button className="button" onClick={handleIndexRepo} disabled={isIndexing}>
            {isIndexing ? 'Indexing...' : 'Index Repo'}
          </button>
          {repoId ? <p className="meta">Active repo: {repoId}</p> : null}
          {repoId ? <p className="meta">Indexed chunks: {indexedChunks}</p> : null}
        </div>

        <div className="block">
          <h2>2. Ask Question</h2>
          <textarea
            className="textarea"
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            placeholder="How does Flask handle errors and exceptions?"
            disabled={!canAsk}
          />
          <button className="button" onClick={handleAsk} disabled={!canAsk || isAsking}>
            {isAsking ? 'Searching...' : 'Ask'}
          </button>
        </div>

        {error ? <p className="error">{error}</p> : null}

        {answer ? (
          <div className="block">
            <h2>Answer</h2>
            <pre className="answer">{answer}</pre>
          </div>
        ) : null}

        {sources.length > 0 ? (
          <div className="block">
            <h2>Sources ({sources.length})</h2>
            <ul className="sources">
              {sources.map((source, index) => (
                <li key={`${source.file}-${source.start_line}-${index}`}>
                  <code>
                    {source.file} L{source.start_line}-L{source.end_line}
                  </code>
                </li>
              ))}
            </ul>
          </div>
        ) : null}
      </section>
    </main>
  )
}

export default App
