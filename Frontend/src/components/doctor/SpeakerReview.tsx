import React, { useState, useRef, useEffect } from 'react';
import { api } from '../../services/api';
import type { SpeakerSegment, DiarizationProposal } from '../../types/intake';
import { Button, Card } from '../ui';

interface SpeakerReviewProps {
  consultationId: string;
  isFinalized?: boolean;
  existingTranscript?: string;
  onApplyTranscript: (
    formattedTranscript: string,
    segments: SpeakerSegment[],
    method: string
  ) => void;
}

export function SpeakerReview({
  consultationId,
  isFinalized = false,
  existingTranscript = '',
  onApplyTranscript,
}: SpeakerReviewProps) {
  // Recording state
  const [isRecording, setIsRecording] = useState(false);
  const [recordSeconds, setRecordSeconds] = useState(0);
  const [audioBlob, setAudioBlob] = useState<Blob | null>(null);
  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const audioChunksRef = useRef<Blob[]>([]);
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);

  // Processing & proposal state
  const [isProcessing, setIsProcessing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [proposal, setProposal] = useState<DiarizationProposal | null>(null);
  const [segments, setSegments] = useState<SpeakerSegment[]>([]);

  // Confirmation modal state
  const [showConfirmModal, setShowConfirmModal] = useState(false);

  useEffect(() => {
    return () => {
      if (timerRef.current) clearInterval(timerRef.current);
      if (mediaRecorderRef.current && mediaRecorderRef.current.state === 'recording') {
        mediaRecorderRef.current.stop();
      }
    };
  }, []);

  const startRecording = async () => {
    setError(null);
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const mimeTypes = ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4', 'audio/ogg'];
      const supportedMime = mimeTypes.find(t => MediaRecorder.isTypeSupported(t)) || '';
      
      const recorder = new MediaRecorder(stream, supportedMime ? { mimeType: supportedMime } : undefined);
      mediaRecorderRef.current = recorder;
      audioChunksRef.current = [];

      recorder.ondataavailable = (e) => {
        if (e.data && e.data.size > 0) {
          audioChunksRef.current.push(e.data);
        }
      };

      recorder.onstop = () => {
        stream.getTracks().forEach(track => track.stop());
        const blob = new Blob(audioChunksRef.current, { type: supportedMime || 'audio/webm' });
        setAudioBlob(blob);
      };

      recorder.start(500);
      setIsRecording(true);
      setRecordSeconds(0);
      timerRef.current = setInterval(() => {
        setRecordSeconds(prev => prev + 1);
      }, 1000);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Microphone access denied or unavailable.');
    }
  };

  const stopRecording = () => {
    if (mediaRecorderRef.current && isRecording) {
      mediaRecorderRef.current.stop();
      setIsRecording(false);
      if (timerRef.current) {
        clearInterval(timerRef.current);
        timerRef.current = null;
      }
    }
  };

  const handleFileUpload = (e: React.ChangeEvent<HTMLInputElement>) => {
    setError(null);
    const file = e.target.files?.[0];
    if (file) {
      setAudioBlob(file);
    }
  };

  const handleRunDiarization = async () => {
    if (!audioBlob) {
      setError('Please record audio or upload an audio file first.');
      return;
    }
    try {
      setIsProcessing(true);
      setError(null);
      const res = await api.diarizeConsultation(consultationId, audioBlob);
      setProposal(res);
      setSegments(res.segments.map(s => ({ ...s })));
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Failed to diarize consultation audio.');
    } finally {
      setIsProcessing(false);
    }
  };

  const handleRoleChange = (index: number, newRole: 'doctor' | 'patient' | 'unknown') => {
    setSegments(prev =>
      prev.map((seg, idx) => (idx === index ? { ...seg, role: newRole } : seg))
    );
  };

  const handleTextChange = (index: number, newText: string) => {
    setSegments(prev =>
      prev.map((seg, idx) => (idx === index ? { ...seg, text: newText } : seg))
    );
  };

  const handleSwapRoles = () => {
    setSegments(prev =>
      prev.map(seg => {
        if (seg.role === 'doctor') return { ...seg, role: 'patient' };
        if (seg.role === 'patient') return { ...seg, role: 'doctor' };
        return seg;
      })
    );
  };

  const computeFormattedTranscript = (): string => {
    return segments
      .filter(s => s.text.trim())
      .map(s => {
        const prefix = s.role === 'doctor' ? 'Doctor' : s.role === 'patient' ? 'Patient' : 'Speaker';
        return `${prefix}: ${s.text.trim()}`;
      })
      .join('\n\n');
  };

  const handleUseTranscriptClick = () => {
    if (existingTranscript && existingTranscript.trim().length > 0) {
      setShowConfirmModal(true);
    } else {
      applyTranscript();
    }
  };

  const applyTranscript = () => {
    const formatted = computeFormattedTranscript();
    const method = proposal?.method || 'text_llm';
    onApplyTranscript(formatted, segments, method);
    setShowConfirmModal(false);
  };

  const formatTimer = (sec: number): string => {
    const m = Math.floor(sec / 60);
    const s = sec % 60;
    return `${m}:${s < 10 ? '0' : ''}${s}`;
  };

  return (
    <Card className="border border-slate-200 bg-white shadow-sm p-4 space-y-4">
      <div className="flex items-center justify-between border-b border-slate-100 pb-3">
        <div>
          <h3 className="text-sm font-semibold text-slate-800">
            🎙️ AI Speaker Identification & Diarization
          </h3>
          <p className="text-xs text-slate-500">
            Automatically differentiate Doctor and Patient voices from consultation audio.
          </p>
        </div>
        {proposal && (
          <div className="flex items-center gap-2">
            <span className="px-2 py-0.5 rounded text-xs font-medium bg-blue-50 text-blue-700 border border-blue-200">
              Method: {proposal.method}
            </span>
            <span className="px-2 py-0.5 rounded text-xs font-semibold bg-amber-50 text-amber-700 border border-amber-200">
              ⚠ AI-diarized, unverified
            </span>
          </div>
        )}
      </div>

      {/* Audio Recording / Upload Section */}
      {!isFinalized && (
        <div className="bg-slate-50 border border-slate-200 rounded-lg p-3 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              {!isRecording ? (
                <Button
                  onClick={startRecording}
                  disabled={isProcessing}
                  variant="secondary"
                  size="sm"
                  className="flex items-center gap-1.5 text-xs text-rose-700 hover:bg-rose-50 border-rose-200"
                >
                  <span className="w-2.5 h-2.5 rounded-full bg-rose-600 animate-pulse" />
                  Record Consultation Audio
                </Button>
              ) : (
                <Button
                  onClick={stopRecording}
                  variant="danger"
                  size="sm"
                  className="flex items-center gap-1.5 text-xs"
                >
                  <span className="w-2.5 h-2.5 bg-white rounded-sm" />
                  Stop Recording ({formatTimer(recordSeconds)})
                </Button>
              )}

              <label className="cursor-pointer">
                <span className="inline-flex items-center px-2.5 py-1.5 rounded text-xs font-medium bg-white text-slate-700 border border-slate-300 hover:bg-slate-100">
                  📁 Upload Audio File
                </span>
                <input
                  type="file"
                  accept="audio/*"
                  onChange={handleFileUpload}
                  className="hidden"
                  disabled={isRecording || isProcessing}
                />
              </label>

              {audioBlob && !isRecording && (
                <span className="text-xs text-emerald-600 font-medium">
                  ✓ Audio ready ({Math.round(audioBlob.size / 1024)} KB)
                </span>
              )}
            </div>

            <Button
              onClick={handleRunDiarization}
              disabled={!audioBlob || isRecording || isProcessing}
              size="sm"
              className="text-xs"
            >
              {isProcessing ? (
                <span className="flex items-center gap-1.5">
                  <span className="w-3.5 h-3.5 border-2 border-white border-t-transparent rounded-full animate-spin" />
                  Identifying Speakers…
                </span>
              ) : (
                'Identify Speakers'
              )}
            </Button>
          </div>

          {error && (
            <div className="p-2.5 rounded text-xs bg-rose-50 text-rose-700 border border-rose-200">
              {error}
            </div>
          )}
        </div>
      )}

      {/* Warnings Banner */}
      {proposal && proposal.warnings && proposal.warnings.length > 0 && (
        <div className="p-3 bg-amber-50 border border-amber-200 rounded-lg text-xs text-amber-800 space-y-1">
          <div className="font-semibold flex items-center gap-1.5">
            <span>⚠</span> Diarization Notice:
          </div>
          <ul className="list-disc pl-5 space-y-0.5">
            {proposal.warnings.map((w, idx) => (
              <li key={idx}>{w}</li>
            ))}
          </ul>
        </div>
      )}

      {/* Diarization Segments Review Table */}
      {segments.length > 0 && (
        <div className="space-y-3">
          <div className="flex items-center justify-between">
            <div className="text-xs font-semibold text-slate-700">
              Review Speaker Turns ({segments.length} segments):
            </div>
            {!isFinalized && (
              <Button
                onClick={handleSwapRoles}
                variant="secondary"
                size="sm"
                className="text-xs"
              >
                ⇄ Swap Doctor & Patient Roles
              </Button>
            )}
          </div>

          <div className="max-h-72 overflow-y-auto border border-slate-200 rounded-md divide-y divide-slate-100 text-xs bg-slate-50">
            {segments.map((seg, idx) => {
              const isDoc = seg.role === 'doctor';
              const isPat = seg.role === 'patient';
              const roleBg = isDoc
                ? 'bg-blue-50 border-blue-200 text-blue-800'
                : isPat
                ? 'bg-emerald-50 border-emerald-200 text-emerald-800'
                : 'bg-slate-100 border-slate-200 text-slate-700';

              const isLowConfidence =
                seg.role === 'unknown' ||
                (seg.confidence !== undefined && seg.confidence !== null && seg.confidence <= 0.7);

              return (
                <div
                  key={seg.id || idx}
                  className={`p-2.5 flex items-start gap-3 transition-colors ${
                    isLowConfidence
                      ? 'bg-amber-50/80 border-l-4 border-l-amber-400 hover:bg-amber-100/70'
                      : 'bg-white hover:bg-slate-50'
                  }`}
                >
                  <div className="w-24 shrink-0 text-slate-400 font-mono text-[11px] pt-1">
                    {seg.start.toFixed(1)}s – {seg.end.toFixed(1)}s
                    {seg.speaker_label && (
                      <div className="text-[10px] text-slate-500 font-sans truncate">
                        {seg.speaker_label}
                      </div>
                    )}
                  </div>

                  <div className="w-28 shrink-0 space-y-1">
                    <select
                      value={seg.role}
                      onChange={(e) => handleRoleChange(idx, e.target.value as 'doctor' | 'patient' | 'unknown')}
                      disabled={isFinalized}
                      className={`w-full py-1 px-1.5 text-xs font-medium rounded border ${roleBg} focus:outline-none focus:ring-1 focus:ring-blue-500`}
                    >
                      <option value="doctor">Doctor</option>
                      <option value="patient">Patient</option>
                      <option value="unknown">Unknown</option>
                    </select>
                    {isLowConfidence && (
                      <span className="inline-block px-1.5 py-0.5 rounded text-[10px] font-semibold bg-amber-100 text-amber-800 border border-amber-300">
                        check this line
                      </span>
                    )}
                  </div>

                  <div className="flex-1">
                    <textarea
                      value={seg.text}
                      onChange={(e) => handleTextChange(idx, e.target.value)}
                      disabled={isFinalized}
                      rows={1}
                      className="w-full text-xs text-slate-800 border border-slate-200 rounded p-1.5 focus:outline-none focus:ring-1 focus:ring-blue-500 resize-y"
                    />
                  </div>
                </div>
              );
            })}
          </div>

          {/* Action Bar */}
          {!isFinalized && (
            <div className="flex items-center justify-between pt-2 border-t border-slate-100">
              <span className="text-xs text-slate-500 italic">
                Doctor must verify and approve speaker roles before applying.
              </span>
              <Button
                onClick={handleUseTranscriptClick}
                size="sm"
                className="text-xs px-4"
              >
                ✓ Use This Transcript
              </Button>
            </div>
          )}
        </div>
      )}

      {/* Confirmation Modal */}
      {showConfirmModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 backdrop-blur-xs p-4">
          <div className="bg-white rounded-lg shadow-xl max-w-md w-full p-5 space-y-4 border border-slate-200 animate-in fade-in zoom-in-95">
            <h4 className="text-sm font-semibold text-slate-900">
              Confirm Transcript Replacement
            </h4>
            <p className="text-xs text-slate-600 leading-relaxed">
              An existing consultation transcript is already present. Do you want to overwrite it with this speaker-diarized transcript?
            </p>
            <div className="flex justify-end gap-2 pt-2">
              <Button
                variant="secondary"
                size="sm"
                onClick={() => setShowConfirmModal(false)}
                className="text-xs"
              >
                Cancel
              </Button>
              <Button
                size="sm"
                onClick={applyTranscript}
                className="text-xs bg-blue-600 hover:bg-blue-700 text-white"
              >
                Confirm & Overwrite
              </Button>
            </div>
          </div>
        </div>
      )}
    </Card>
  );
}
