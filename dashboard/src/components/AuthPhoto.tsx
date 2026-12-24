import { useEffect, useState } from "react";
import { api } from "../api/client";

/** Photos need the auth header, so fetch them as blobs instead of using a plain <img src>. */
export function AuthPhoto({ personId, faceId }: { personId: number; faceId: number }) {
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    let u: string | null = null;
    api.facePhoto(personId, faceId).then((b) => {
      u = URL.createObjectURL(b);
      setUrl(u);
    }).catch(() => {});
    return () => {
      if (u) URL.revokeObjectURL(u);
    };
  }, [personId, faceId]);
  return url ? <img src={url} alt="Enrolled face" /> : <div className="photo-placeholder" />;
}
