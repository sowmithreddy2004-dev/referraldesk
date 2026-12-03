import { useCallback, useEffect, useRef, useState } from "react";

/** Voice input. Uses the browser's own speech recognition when it has one (Chrome, Edge, Safari),
 *  showing words as they're spoken; otherwise records a short clip and has the server's Whisper
 *  service turn it into text. onFinal(text) is called with what was said. */
export function useVoiceInput({ onInterim, onFinal, onError }) {
  const [listening, setListening] = useState(false);
  const rec = useRef(null);
  const media = useRef(null);
  const SR = typeof window !== "undefined" ? (window.SpeechRecognition || window.webkitSpeechRecognition) : null;
  const canRecord = typeof window !== "undefined" && !!(navigator.mediaDevices && window.MediaRecorder);
  const supported = !!SR || canRecord;

  const stop = useCallback(() => {
    if (rec.current) rec.current.stop();
    if (media.current && media.current.state !== "inactive") media.current.stop();
  }, []);

  const start = useCallback(async () => {
    if (listening) { stop(); return; }
    if (SR) {
      const r = new SR();
      r.lang = navigator.language || "en-US";
      r.interimResults = true;
      r.continuous = false;
      let finalText = "";
      r.onresult = (e) => {
        let interim = "";
        for (let i = e.resultIndex; i < e.results.length; i++) {
          if (e.results[i].isFinal) finalText += e.results[i][0].transcript;
          else interim += e.results[i][0].transcript;
        }
        onInterim?.((finalText + interim).trim());
      };
      r.onerror = (e) => { if (e.error !== "no-speech" && e.error !== "aborted") onError?.(e.error === "not-allowed" ? "Allow the microphone to talk to the assistant." : "Couldn't hear that. Try again."); };
      r.onend = () => { setListening(false); rec.current = null; if (finalText.trim()) onFinal?.(finalText.trim()); };
      rec.current = r;
      setListening(true);
      r.start();
      return;
    }
    if (!canRecord) { onError?.("This browser can't record audio."); return; }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const chunks = [];
      const m = new MediaRecorder(stream);
      m.ondataavailable = (e) => e.data.size && chunks.push(e.data);
      m.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop());
        setListening(false);
        onInterim?.("Turning your words into text…");
        const fd = new FormData();
        fd.append("file", new Blob(chunks, { type: m.mimeType || "audio/webm" }), "speech.webm");
        try {
          const res = await fetch("/api/assistant/transcribe", { method: "POST", body: fd });
          const j = await res.json();
          if (!res.ok) throw new Error(j.detail || "Couldn't transcribe");
          onFinal?.(j.text);
        } catch (err) { onInterim?.(""); onError?.(err.message); }
      };
      media.current = m;
      setListening(true);
      m.start();
      setTimeout(() => { if (m.state === "recording") m.stop(); }, 30000); // safety stop
    } catch {
      onError?.("Allow the microphone to talk to the assistant.");
    }
  }, [SR, canRecord, listening, onError, onFinal, onInterim, stop]);

  useEffect(() => () => stop(), [stop]);
  return { supported, listening, start, stop, live: !!SR };
}

/** Reads text aloud with the browser's built-in voice. */
export function speak(text) {
  if (!("speechSynthesis" in window) || !text) return;
  window.speechSynthesis.cancel();
  const u = new SpeechSynthesisUtterance(text.replace(/[•\n]+/g, ". ").slice(0, 600));
  u.rate = 1.03;
  window.speechSynthesis.speak(u);
}
