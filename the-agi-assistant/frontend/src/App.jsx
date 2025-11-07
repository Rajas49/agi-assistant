import { useEffect, useMemo, useState } from "react";
import axios from "axios";

const API_BASE = "http://localhost:8765";

const initialStatus = {
  screen_recorder: false,
  audio_recorder: false,
  vosk_model_available: false,
  ollama_model: "unknown",
};

export default function App() {
  const [status, setStatus] = useState(initialStatus);
  const [observations, setObservations] = useState([]);
  const [insight, setInsight] = useState(null);
  const [latestScreenshot, setLatestScreenshot] = useState(null);

  useEffect(() => {
    fetchStatus();
    fetchObservations();
    fetchInsight();
  }, []);

  useEffect(() => {
    const ws = new WebSocket("ws://localhost:8765/ws/observations");
    ws.onmessage = (event) => {
      const observation = JSON.parse(event.data);
      setObservations((prev) => [observation, ...prev].slice(0, 10));
      const screenshotPath = observation?.source?.screenshot;
      if (screenshotPath) {
        setLatestScreenshot(filenameFromPath(screenshotPath));
      }
      if (observation?.insight) {
        setInsight(observation.insight);
      }
    };
    ws.onerror = () => {
      console.warn("Live observation stream unavailable. Retrying in 10 seconds.");
      setTimeout(fetchObservations, 10_000);
    };
    return () => ws.close();
  }, []);

  async function fetchStatus() {
    try {
      const { data } = await axios.get(`${API_BASE}/status`);
      setStatus(data);
    } catch (error) {
      console.error("Failed to fetch status", error);
    }
  }

  async function fetchObservations() {
    try {
      const { data } = await axios.get(`${API_BASE}/observations`, { params: { limit: 10 } });
      setObservations(data);
      if (data.length > 0) {
        setLatestScreenshot(filenameFromPath(data[0]?.source?.screenshot));
      }
    } catch (error) {
      console.error("Failed to fetch observations", error);
    }
  }

  async function fetchInsight() {
    try {
      const { data } = await axios.get(`${API_BASE}/insights/latest`);
      setInsight(data);
    } catch {
      /** wait until an insight exists */
    }
  }

  const screenshotUrl = useMemo(() => {
    if (!latestScreenshot) return null;
    const timestamp = Date.now();
    return `${API_BASE}/screens/${latestScreenshot}?t=${timestamp}`;
  }, [latestScreenshot]);

  return (
    <div className="app">
      <header>
        <h1>The AGI Assistant</h1>
        <p>Observe. Understand. Automate. 100% local.</p>
      </header>

      <section className="grid">
        <div className="card">
          <h2>System Status</h2>
          <div className="status-grid">
            <StatusPill label="Screen Recorder" online={status.screen_recorder} />
            <StatusPill label="Audio Recorder" online={status.audio_recorder} />
            <StatusPill label="Vosk Model" online={status.vosk_model_available} />
            <StatusPill label={`LLM: ${status.ollama_model}`} online />
          </div>
        </div>

        <div className="card">
          <h2>Live Screen</h2>
          {screenshotUrl ? (
            <img className="screenshot" src={screenshotUrl} alt="Latest observed screenshot" />
          ) : (
            <p>No screenshots captured yet.</p>
          )}
        </div>

        <div className="card observations">
          <h2>Recent Observations</h2>
          <ul>
            {observations.map((observation) => (
              <li key={observation.timestamp}>
                <strong>{new Date(observation.timestamp).toLocaleTimeString()}</strong>
                <div>{observation.summary}</div>
                {observation.structured && (
                  <pre style={{ whiteSpace: "pre-wrap" }}>
                    {JSON.stringify(observation.structured, null, 2)}
                  </pre>
                )}
              </li>
            ))}
          </ul>
        </div>

        <div className="card">
          <h2>Insights</h2>
          {insight ? (
            <div>
              <p>Generated {new Date(insight.timestamp).toLocaleTimeString()}</p>
              <ul>
                {insight.suggestions?.map((suggestion) => (
                  <li key={suggestion}>{suggestion}</li>
                ))}
              </ul>
            </div>
          ) : (
            <p>Waiting for repeated patterns to emerge.</p>
          )}
        </div>
      </section>
    </div>
  );
}

function StatusPill({ label, online }) {
  return (
    <div className={`status-pill ${online ? "" : "offline"}`}>
      {label}: {online ? "Online" : "Offline"}
    </div>
  );
}

function filenameFromPath(path) {
  if (!path) return null;
  const segments = path.split(/[\\/]/);
  return segments[segments.length - 1] || null;
}
