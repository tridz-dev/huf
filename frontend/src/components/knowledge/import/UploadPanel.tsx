import { useId, useRef, useState } from 'react';
import { FileArchive, FileText, Upload, X } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Progress } from '@/components/ui/progress';
import { ProgressAnnouncer } from '@/components/a11y/ProgressAnnouncer';
import { cn } from '@/lib/utils';
import { MAX_FILE_MB, formatSize, isZip, stageFiles, type StagedFile } from './importHelpers';

interface UploadPanelProps {
  staged: StagedFile[];
  allowedExtensions: string[];
  maxMb?: number;
  disabled?: boolean;
  onChange: (next: StagedFile[]) => void;
}

export function UploadPanel({ staged, allowedExtensions, maxMb = MAX_FILE_MB, disabled, onChange }: UploadPanelProps) {
  const [dragOver, setDragOver] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const labelId = useId();

  const add = (list: FileList | File[] | null) => {
    if (!list || list.length === 0 || disabled) return;
    onChange([...staged, ...stageFiles(Array.from(list), allowedExtensions, staged)]);
  };

  const uploading = staged.filter((x) => x.progress !== undefined && !x.uploaded && !x.failed && !x.rejected);
  const ok = staged.filter((x) => x.uploaded).length;
  const bad = staged.filter((x) => x.failed || x.rejected).length;
  const doneText = staged.length > 0 && uploading.length === 0 && (ok > 0 || bad > 0)
    ? `${ok} ${ok === 1 ? 'file' : 'files'} ready${bad > 0 ? `, ${bad} failed` : ''}.` : undefined;
  const percent = uploading.length ? Math.round(uploading.reduce((a, x) => a + (x.progress ?? 0), 0) / uploading.length) : undefined;
  return (
    <div className="space-y-3">
      <ProgressAnnouncer label="Uploading files" percent={percent} doneText={doneText} />
      <div
        data-testid="upload-dropzone"
        className={cn(
          'flex cursor-pointer flex-col focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring items-center justify-center gap-2 rounded-md border border-dashed p-8 text-center transition-colors',
          dragOver ? 'border-primary bg-primary/5' : 'border-input',
          disabled && 'pointer-events-none opacity-60',
        )}
        role="button"
        tabIndex={disabled ? -1 : 0}
        aria-labelledby={labelId}
        onClick={() => inputRef.current?.click()}
        onKeyDown={(e) => {
          if (e.target === e.currentTarget && (e.key === 'Enter' || e.key === ' ')) {
            e.preventDefault();
            inputRef.current?.click();
          }
        }}
        onDragOver={(e) => {
          e.preventDefault();
          setDragOver(true);
        }}
        onDragLeave={() => setDragOver(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragOver(false);
          add(e.dataTransfer.files);
        }}
      >
        <Upload className="h-6 w-6 text-steel-soft" />
        <p id={labelId} className="text-sm">
          Drop files anywhere here, or <span className="text-signal-ink underline">choose files</span>
        </p>
        <p className="text-xs text-steel-soft">
          PDF, Word, PowerPoint, Excel, CSV, text, Markdown or web pages · up to {maxMb} MB each · a .zip is unpacked
        </p>
        <Input
          ref={inputRef}
          type="file"
          multiple
          aria-label="Choose files"
          className="hidden"
          data-testid="upload-input"
          onChange={(e) => {
            add(e.target.files);
            e.target.value = '';
          }}
        />
      </div>

      {staged.length > 0 && (
        <ul className="max-h-56 space-y-2 overflow-auto">
          {staged.map((s) => {
            const Icon = isZip(s.file) ? FileArchive : FileText;
            return (
              <li key={s.id} className="flex items-center gap-3 rounded-md border p-2.5">
                <Icon className="h-4 w-4 flex-shrink-0 text-steel-soft" />
                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm">{s.file.name}</p>
                  {s.rejected || s.failed ? (
                    <div>
                      <p className="text-xs text-destructive">{s.rejected ?? s.failed}</p>
                      {s.detail && (
                        <details className="text-xs text-steel">
                          <summary className="cursor-pointer">Technical details</summary>
                          <code className="break-all">{s.detail}</code>
                        </details>
                      )}
                    </div>
                  ) : s.uploaded ? (
                    <p className="text-xs text-good">Ready · {formatSize(s.file.size)}</p>
                  ) : s.progress !== undefined ? (
                    <Progress value={s.progress} aria-label={`Uploading ${s.file.name}`} className="mt-1 h-1" />
                  ) : (
                    <p className="text-xs text-steel-soft">
                      {formatSize(s.file.size)}
                      {isZip(s.file) ? ', will be unpacked' : ''}
                    </p>
                  )}
                </div>
                {!disabled && (
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon-sm"
                    aria-label={`Remove ${s.file.name}`}
                    onClick={() => onChange(staged.filter((x) => x.id !== s.id))}
                  >
                    <X className="h-3.5 w-3.5" />
                  </Button>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
