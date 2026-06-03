import React, { useState, useEffect, useMemo, useRef } from 'react';
import { Send, Bot, User, RefreshCw, AlertCircle, CheckCircle2 } from 'lucide-react';
import ReactMarkdown from 'react-markdown';

const API_BASE = import.meta.env.VITE_API_URL ?? 'http://localhost:8000';

const App = () => {
  const [history, setHistory] = useState([
    {
      role: 'agent',
      text: '¡Hola! Soy tu asistente de visitas técnicas, te puedo ayudar agendando, reagendando o cancelando visitas. ¿Qué deseas hacer?',
      timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
    }
  ]);
  const [input, setInput] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const scrollRef = useRef(null);

  // Generación de sesión profesional
  const sessionId = useMemo(() => {
    const existing = localStorage.getItem('sessionId');
    if (existing) return existing;
    const generated = `ssn-${Math.random().toString(36).substr(2, 9)}`;
    localStorage.setItem('sessionId', generated);
    return generated;
  }, []);

  // Auto-scroll al último mensaje
  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [history]);

  const sendMessage = async (message) => {
    const textToSend = message || input;
    if (!textToSend.trim()) return;

    const userMessage = { 
      role: 'user', 
      text: textToSend,
      timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
    };

    setHistory((prev) => [...prev, userMessage]);
    setInput('');
    setLoading(true);
    setError(null);

    // Añadir mensaje placeholder del agente que iremos llenando con los chunks
    const agentPlaceholder = {
      role: 'agent',
      text: '',
      options: [],
      timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
      streaming: true,
    };
    setHistory((prev) => [...prev, agentPlaceholder]);
    const agentIdx = (h) => h.length - 1;

    try {
      const response = await fetch(`${API_BASE}/chat/stream`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ session_id: sessionId, message: textToSend }),
      });

      if (!response.ok) throw new Error('Error de conexión con el servidor');

      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = '';

      while (true) {
        const { done, value } = await reader.read();

        // Procesar cualquier dato restante en el buffer al terminar
        const fragment = done ? '' : decoder.decode(value, { stream: true });
        buffer += fragment;
        const lines = buffer.split('\n');
        buffer = done ? '' : lines.pop(); // guardar línea incompleta solo si no terminó

        for (const line of lines) {
          if (!line.startsWith('data: ')) continue;
          const raw = line.slice(6).trim();
          if (!raw) continue;

          let chunk;
          try { chunk = JSON.parse(raw); } catch { continue; }

          if (chunk.error) {
            setHistory((prev) => {
              const updated = [...prev];
              updated[agentIdx(updated)] = {
                ...updated[agentIdx(updated)],
                text: 'Lo siento, hubo un error técnico. Por favor intenta de nuevo.',
                streaming: false,
                isError: true,
              };
              return updated;
            });
            break;
          }

          if (chunk.text) {
            setHistory((prev) => {
              const updated = [...prev];
              const last = updated[agentIdx(updated)];
              updated[agentIdx(updated)] = { ...last, text: last.text + chunk.text };
              return updated;
            });
          }

          if (chunk.done) {
            setHistory((prev) => {
              const updated = [...prev];
              updated[agentIdx(updated)] = {
                ...updated[agentIdx(updated)],
                options: chunk.options ?? [],
                streaming: false,
              };
              return updated;
            });
            setLoading(false);
          }
        }

        if (done) break;
      }

      // Si el stream terminó sin recibir chunk.done, cerrar el placeholder
      setHistory((prev) => {
        const updated = [...prev];
        const last = updated[agentIdx(updated)];
        if (last?.streaming) {
          updated[agentIdx(updated)] = { ...last, streaming: false };
        }
        return updated;
      });
    } catch (err) {
      setError("No se pudo enviar el mensaje. Intenta de nuevo.");
      setHistory((prev) => {
        const updated = [...prev];
        updated[agentIdx(updated)] = {
          ...updated[agentIdx(updated)],
          text: 'Lo siento, hubo un error técnico. Por favor revisa tu conexión.',
          streaming: false,
          isError: true,
        };
        return updated;
      });
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen bg-slate-50 flex flex-col font-sans text-slate-900">
      {/* Header Profesional */}
      <header className="bg-white border-b border-slate-200 px-6 py-4 sticky top-0 z-10 shadow-sm">
        <div className="max-w-4xl mx-auto flex justify-between items-center">
          <div className="flex items-center gap-3">
            <div className="bg-blue-600 p-2 rounded-lg">
              <Bot size={24} className="text-white" />
            </div>
            <div>
              <h1 className="text-lg font-bold text-slate-800 leading-tight">Agente Técnico AI</h1>
              <div className="flex items-center gap-1.5">
                <span className="w-2 h-2 bg-green-500 rounded-full animate-pulse"></span>
                <span className="text-xs text-slate-500 font-medium">Sistema Activo</span>
              </div>
            </div>
          </div>
          <div className="hidden md:block text-right">
            <p className="text-[10px] uppercase tracking-wider text-slate-400 font-bold">ID de Sesión</p>
            <code className="text-xs text-slate-600 bg-slate-100 px-2 py-1 rounded">{sessionId}</code>
          </div>
        </div>
      </header>

      {/* Contenedor de Chat */}
      <main className="flex-1 max-w-4xl w-full mx-auto p-4 md:p-6 flex flex-col">
        <div 
          ref={scrollRef}
          className="flex-1 space-y-6 overflow-y-auto pr-2 custom-scrollbar"
          style={{ maxHeight: 'calc(100vh - 250px)' }}
        >
          {history.map((m, idx) => (
            <div key={idx} className={`flex ${m.role === 'user' ? 'justify-end' : 'justify-start'}`}>
              <div className={`flex gap-3 max-w-[85%] ${m.role === 'user' ? 'flex-row-reverse' : ''}`}>
                {/* Avatar */}
                <div className={`w-8 h-8 rounded-full flex items-center justify-center shrink-0 shadow-sm ${
                  m.role === 'user' ? 'bg-blue-100 text-blue-600' : 'bg-white border border-slate-200 text-slate-600'
                }`}>
                  {m.role === 'user' ? <User size={16} /> : <Bot size={16} />}
                </div>

                {/* Burbuja de Mensaje */}
                <div className="flex flex-col">
                  <div className={`px-4 py-3 rounded-2xl shadow-sm text-sm leading-relaxed ${
                    m.role === 'user' 
                      ? 'bg-blue-600 text-white rounded-tr-none' 
                      : 'bg-white border border-slate-200 text-slate-700 rounded-tl-none'
                  }`}>
                    {m.role === 'user' ? (
                      m.text
                    ) : (
                      m.streaming && !m.text ? (
                        <div className="flex gap-1 py-1">
                          <span className="w-1.5 h-1.5 bg-slate-300 rounded-full animate-bounce"></span>
                          <span className="w-1.5 h-1.5 bg-slate-300 rounded-full animate-bounce [animation-delay:0.2s]"></span>
                          <span className="w-1.5 h-1.5 bg-slate-300 rounded-full animate-bounce [animation-delay:0.4s]"></span>
                        </div>
                      ) : (
                        <ReactMarkdown
                          components={{
                            p: ({ children }) => <p className="mb-2 last:mb-0">{children}</p>,
                            ul: ({ children }) => <ul className="list-disc list-inside space-y-1 mb-2">{children}</ul>,
                            ol: ({ children }) => <ol className="list-decimal list-inside space-y-1 mb-2">{children}</ol>,
                            li: ({ children }) => <li className="ml-2">{children}</li>,
                            strong: ({ children }) => <strong className="font-semibold">{children}</strong>,
                            em: ({ children }) => <em className="italic">{children}</em>,
                          }}
                        >
                          {m.text}
                        </ReactMarkdown>
                      )
                    )}
                  </div>
                  
                  {/* Info del mensaje */}
                  <span className={`text-[10px] mt-1 text-slate-400 ${m.role === 'user' ? 'text-right' : 'text-left'}`}>
                    {m.timestamp}
                  </span>

                  {/* Opciones Interactivas */}
                  {m.options?.length > 0 && (
                    <div className="mt-3 flex flex-wrap gap-2">
                      {m.options.map((opt, i) => (
                        <button
                          key={i}
                          onClick={() => sendMessage(opt.label || opt.text)}
                          className="text-xs bg-white border border-blue-200 text-blue-600 px-3 py-1.5 rounded-full hover:bg-blue-50 hover:border-blue-400 transition-all shadow-sm font-medium"
                        >
                          {opt.label || opt.text}
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            </div>
          ))}

          {loading && history[history.length - 1]?.streaming !== true && (
            <div className="flex justify-start">
              <div className="bg-white border border-slate-200 px-4 py-3 rounded-2xl rounded-tl-none shadow-sm flex items-center gap-2">
                <div className="flex gap-1">
                  <span className="w-1.5 h-1.5 bg-slate-300 rounded-full animate-bounce"></span>
                  <span className="w-1.5 h-1.5 bg-slate-300 rounded-full animate-bounce [animation-delay:0.2s]"></span>
                  <span className="w-1.5 h-1.5 bg-slate-300 rounded-full animate-bounce [animation-delay:0.4s]"></span>
                </div>
              </div>
            </div>
          )}
        </div>
      </main>

      {/* Footer / Input Fijo */}
      <footer className="bg-white border-t border-slate-200 p-4 md:p-6 shadow-[0_-4px_20px_rgba(0,0,0,0.03)]">
        <div className="max-w-4xl mx-auto">
          <form
            onSubmit={(e) => { e.preventDefault(); sendMessage(); }}
            className="relative flex items-center gap-2"
          >
            <input
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder="Escribe tu requerimiento aquí..."
              disabled={loading}
              className="w-full pl-4 pr-12 py-3.5 bg-slate-50 border border-slate-200 rounded-xl focus:outline-none focus:ring-2 focus:ring-blue-500/20 focus:border-blue-500 transition-all text-sm"
            />
            <button
              type="submit"
              disabled={loading || !input.trim()}
              className={`absolute right-2 p-2 rounded-lg transition-all ${
                loading || !input.trim() 
                ? 'text-slate-300 cursor-not-allowed' 
                : 'text-blue-600 hover:bg-blue-50'
              }`}
            >
              {loading ? <RefreshCw className="animate-spin" size={20} /> : <Send size={20} />}
            </button>
          </form>
          
          {error && (
            <div className="mt-2 flex items-center gap-2 text-red-500 text-xs font-medium">
              <AlertCircle size={14} />
              {error}
            </div>
          )}
          
          <p className="mt-3 text-[11px] text-center text-slate-400">
            Backend Endpoint: <span className="font-mono text-slate-500">{API_BASE}/chat</span>
          </p>
        </div>
      </footer>
    </div>
  );
};

export default App;