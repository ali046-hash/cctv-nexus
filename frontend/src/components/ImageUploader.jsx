import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import api from "@/lib/api";
import { Button } from "@/components/ui/button";
import { ImagePlus, X, Loader2, Eye } from "lucide-react";
import { toast } from "sonner";

const MAX_BYTES = 15 * 1024 * 1024;
const ACCEPTED = "image/png,image/jpeg,image/webp,image/gif,image/heic,image/heif";

/**
 * Reusable image attachment widget.
 * Stores file IDs in the parent form (string array).
 *
 * Props:
 *  - value: string[]                file IDs already attached
 *  - onChange: (string[]) => void   called with new file ID list
 *  - readOnly?: boolean
 *  - label?: string
 */
export default function ImageUploader({ value = [], onChange, readOnly = false, label = "Photos" }) {
  const inputRef = useRef(null);
  const [uploading, setUploading] = useState(false);
  const [previewId, setPreviewId] = useState(null);

  const handleFiles = async (files) => {
    if (!files?.length) return;
    setUploading(true);
    const newIds = [];
    for (const f of files) {
      if (f.size > MAX_BYTES) {
        toast.error(`${f.name}: 15 MB sınırını aşıyor`);
        continue;
      }
      const fd = new FormData();
      fd.append("file", f);
      try {
        const r = await api.post("/uploads", fd, {
          headers: { "Content-Type": "multipart/form-data" },
        });
        newIds.push(r.data.id);
      } catch (e) {
        toast.error(e.response?.data?.detail || `${f.name} yüklenemedi`);
      }
    }
    setUploading(false);
    if (newIds.length) {
      onChange([...(value || []), ...newIds]);
      toast.success(`${newIds.length} dosya yüklendi`);
    }
    if (inputRef.current) inputRef.current.value = "";
  };

  const remove = (id) => {
    if (!window.confirm("Bu görseli kaldırmak istediğinize emin misiniz?")) return;
    onChange((value || []).filter((x) => x !== id));
  };

  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between">
        <span className="text-xs uppercase tracking-wider font-semibold text-slate-600">
          {label}{value?.length ? ` (${value.length})` : ""}
        </span>
        {!readOnly && (
          <div className="flex items-center gap-2">
            <input
              ref={inputRef}
              type="file"
              accept={ACCEPTED}
              multiple
              className="hidden"
              data-testid="image-uploader-input"
              onChange={(e) => handleFiles(Array.from(e.target.files || []))}
            />
            <Button
              type="button"
              size="sm"
              variant="outline"
              disabled={uploading}
              onClick={() => inputRef.current?.click()}
              data-testid="image-uploader-btn"
            >
              {uploading ? (
                <Loader2 className="w-3.5 h-3.5 mr-1 animate-spin" />
              ) : (
                <ImagePlus className="w-3.5 h-3.5 mr-1" />
              )}
              {uploading ? "Yükleniyor…" : "Görsel Ekle"}
            </Button>
          </div>
        )}
      </div>

      {(!value || value.length === 0) && !readOnly && (
        <div
          onDragOver={(e) => e.preventDefault()}
          onDrop={(e) => {
            e.preventDefault();
            if (readOnly) return;
            handleFiles(Array.from(e.dataTransfer.files || []));
          }}
          onClick={() => inputRef.current?.click()}
          className="border-2 border-dashed border-slate-300 rounded-lg p-6 text-center text-sm text-slate-500 cursor-pointer hover:border-slate-500 hover:bg-slate-50 transition"
          data-testid="image-uploader-dropzone"
        >
          Masaüstünden sürükleyip bırakın veya tıklayın
        </div>
      )}

      {value?.length > 0 && (
        <div className="grid grid-cols-3 sm:grid-cols-4 md:grid-cols-6 gap-2">
          {value.map((id) => (
            <Thumbnail
              key={id}
              id={id}
              onRemove={readOnly ? null : () => remove(id)}
              onPreview={() => setPreviewId(id)}
            />
          ))}
        </div>
      )}

      {previewId && (
        <Lightbox id={previewId} onClose={() => setPreviewId(null)} />
      )}
    </div>
  );
}

/**
 * Shows a stored photo. The file is fetched with the Authorization header and shown through a
 * local blob: URL, so no access token ever appears in an image address or a server log.
 */
export function AuthedImage({ id, className = "", alt = "" }) {
  const [blobUrl, setBlobUrl] = useState(null);
  useEffect(() => {
    let cancelled = false;
    let createdUrl = null;
    (async () => {
      try {
        const r = await api.get(`/uploads/${id}?size=thumb`, { responseType: "blob" });
        if (cancelled) return;
        createdUrl = URL.createObjectURL(r.data);
        setBlobUrl(createdUrl);
      } catch {
        /* the slot stays empty when the photo cannot be shown */
      }
    })();
    return () => {
      cancelled = true;
      if (createdUrl) URL.revokeObjectURL(createdUrl);
    };
  }, [id]);
  return blobUrl ? <img src={blobUrl} alt={alt} className={className} /> : null;
}

function Thumbnail({ id, onRemove, onPreview }) {
  const [blobUrl, setBlobUrl] = useState(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let cancelled = false;
    let createdUrl = null;
    (async () => {
      try {
        // the small preview; the full photo opens in the lightbox
        const r = await api.get(`/uploads/${id}?size=thumb`, { responseType: "blob" });
        if (cancelled) return;
        createdUrl = URL.createObjectURL(r.data);
        setBlobUrl(createdUrl);
      } catch {
        if (!cancelled) setFailed(true);
      }
    })();
    return () => {
      cancelled = true;
      if (createdUrl) URL.revokeObjectURL(createdUrl);
    };
  }, [id]);

  return (
    <div className="relative group aspect-square bg-slate-100 rounded overflow-hidden border border-slate-200" data-testid="image-uploader-thumb">
      {failed ? (
        <div className="w-full h-full flex items-center justify-center text-xs text-slate-400">404</div>
      ) : blobUrl ? (
        <img
          src={blobUrl}
          alt=""
          className="w-full h-full object-cover cursor-zoom-in"
          onClick={onPreview}
        />
      ) : (
        <div className="w-full h-full flex items-center justify-center">
          <Loader2 className="w-4 h-4 animate-spin text-slate-400" />
        </div>
      )}
      <div className="absolute top-1 right-1 flex gap-1 opacity-0 group-hover:opacity-100 transition">
        <button
          type="button"
          onClick={onPreview}
          className="p-1 bg-black/60 text-white rounded hover:bg-black/80"
          title="Görüntüle"
        >
          <Eye className="w-3 h-3" />
        </button>
        {onRemove && (
          <button
            type="button"
            onClick={onRemove}
            className="p-1 bg-red-600/90 text-white rounded hover:bg-red-700"
            title="Kaldır"
            data-testid="image-uploader-remove"
          >
            <X className="w-3 h-3" />
          </button>
        )}
      </div>
    </div>
  );
}

function Lightbox({ id, onClose }) {
  const [blobUrl, setBlobUrl] = useState(null);
  useEffect(() => {
    let cancelled = false;
    let createdUrl = null;
    (async () => {
      try {
        const r = await api.get(`/uploads/${id}`, { responseType: "blob" });
        if (cancelled) return;
        createdUrl = URL.createObjectURL(r.data);
        setBlobUrl(createdUrl);
      } catch {
        /* silently ignore lightbox load errors */
      }
    })();
    return () => {
      cancelled = true;
      if (createdUrl) URL.revokeObjectURL(createdUrl);
    };
  }, [id]);

  return createPortal(
    <div
      className="fixed inset-0 bg-black/80 z-50 flex items-center justify-center p-4"
      onClick={onClose}
      data-testid="image-lightbox"
    >
      <button
        className="absolute top-4 right-4 text-white hover:text-amber-300"
        onClick={onClose}
      >
        <X className="w-6 h-6" />
      </button>
      {blobUrl ? (
        <img
          src={blobUrl}
          alt=""
          className="max-w-full max-h-full object-contain"
          onClick={(e) => e.stopPropagation()}
        />
      ) : (
        <Loader2 className="w-8 h-8 animate-spin text-white" />
      )}
    </div>
  , document.body);
}
