import { FormEvent, useState } from "react";
import { api, type EnrollResult, type Group, type ImportResult, type Person, type PersonInput } from "../api/client";
import { AuthPhoto } from "../components/AuthPhoto";
import { CaptureFaces } from "../components/CaptureFaces";
import { Empty, ErrorNote, GroupSelect, Modal, PageHeader } from "../components/ui";
import { useAction, useAsync } from "../hooks/useAsync";
import { can, useAuth } from "../stores/auth";
import { download } from "../utils";

function enrolMessage(r: EnrollResult) {
  return [`Added ${r.faces_added} photo${r.faces_added === 1 ? "" : "s"}.`,
    ...r.errors.map((e) => `Skipped ${e}`), ...r.warnings].join(" ");
}

function errorText(e: any) {
  const errs = e?.details?.errors as string[] | undefined;
  return errs?.length ? `${e.message}: ${errs.join("; ")}` : e?.message ?? String(e);
}

export function People() {
  const user = useAuth((s) => s.user);
  const admin = can.edit(user);
  const [search, setSearch] = useState("");
  const [groupId, setGroupId] = useState<number | null>(null);
  const [adding, setAdding] = useState(false);
  const [importing, setImporting] = useState(false);
  const [selected, setSelected] = useState<Person | null>(null);
  const people = useAsync(() => api.persons(search, groupId), [search, groupId]);
  const groups = useAsync(() => api.groups(), []);

  return (
    <>
      <PageHeader title="People">
        <input placeholder="Search name or ID" value={search} onChange={(e) => setSearch(e.target.value)} />
        <GroupSelect groups={groups.data} value={groupId} onChange={setGroupId} />
        {admin && <button onClick={() => setImporting(true)}>Import CSV</button>}
        {admin && <button className="primary" onClick={() => setAdding(true)}>Add person</button>}
      </PageHeader>
      <ErrorNote error={people.error} />
      <section className="card flush">
        {!people.data?.length ? (
          <Empty>
            {people.loading ? "Loading…" : search || groupId ? "No one matches." :
              "No one yet. Add a person (or import a class list), record consent, then add 3–5 clear photos of their face."}
          </Empty>
        ) : (
          <table>
            <thead>
              <tr><th>Name</th><th>ID</th><th>Class</th><th>Type</th><th>Consent</th><th>Face photos</th><th>Status</th></tr>
            </thead>
            <tbody>
              {people.data.map((p) => (
                <tr key={p.id} className={admin ? "clickable" : ""} onClick={() => admin && setSelected(p)}>
                  <td><strong>{p.name}</strong></td>
                  <td>{p.employee_code}</td>
                  <td>{p.group_name ?? "—"}</td>
                  <td>{p.person_type === "staff" ? "Staff" : "Student"}</td>
                  <td>{p.consent_given ? "Recorded" : <span className="badge late">Missing</span>}</td>
                  <td>{p.face_count === 0 ? <span className="badge absent">None: can't be recognised</span> : p.face_count}</td>
                  <td>{p.active ? "Active" : <span className="muted">Inactive</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      {adding && (
        <PersonForm groups={groups.data ?? []} onClose={() => setAdding(false)}
          onSaved={(p) => { setAdding(false); people.reload(); setSelected(p); }} />
      )}
      {importing && <ImportPeople onClose={() => { setImporting(false); people.reload(); groups.reload(); }} />}
      {selected && (
        <PersonPanel person={selected} groups={groups.data ?? []}
          onClose={() => { setSelected(null); people.reload(); }} />
      )}
    </>
  );
}

function PersonForm({ person, groups, onClose, onSaved }: {
  person?: Person; groups: Group[]; onClose: () => void; onSaved: (p: Person) => void;
}) {
  const [f, setF] = useState<PersonInput>({
    name: person?.name ?? "", employee_code: person?.employee_code ?? "", person_type: person?.person_type ?? "student",
    department: person?.department ?? "", group_id: person?.group_id ?? null,
    consent_given: person?.consent_given ?? false, consent_by: person?.consent_by ?? "",
  });
  const act = useAction();
  const set = (patch: Partial<PersonInput>) => setF((x) => ({ ...x, ...patch }));

  async function submit(e: FormEvent) {
    e.preventDefault();
    const body = { ...f, department: f.department || null, consent_by: f.consent_by || null };
    const p = await act.run(() => (person ? api.updatePerson(person.id, body) : api.createPerson(body)));
    if (p) onSaved(p);
  }

  return (
    <Modal title={person ? `Edit ${person.name}` : "Add person"} onClose={onClose}>
      <form onSubmit={submit} className="form">
        <label>Full name<input required value={f.name} onChange={(e) => set({ name: e.target.value })} autoFocus /></label>
        {!person && (
          <label>Student / employee ID<input required value={f.employee_code} onChange={(e) => set({ employee_code: e.target.value })} /></label>
        )}
        <div className="row">
          <label>Type
            <select value={f.person_type} onChange={(e) => set({ person_type: e.target.value as "student" | "staff" })}>
              <option value="student">Student</option><option value="staff">Staff</option>
            </select>
          </label>
          <label>Class / department
            <GroupSelect groups={groups} value={f.group_id ?? null} onChange={(g) => set({ group_id: g })} none="No class" />
          </label>
        </div>
        <label>Notes / department text (optional)<input value={f.department ?? ""} onChange={(e) => set({ department: e.target.value })} /></label>
        <fieldset className="consent">
          <legend>Consent for face recognition</legend>
          <label className="check">
            <input type="checkbox" checked={f.consent_given} onChange={(e) => set({ consent_given: e.target.checked })} />
            Written consent has been given
          </label>
          <label>Given by (for a child, the parent or guardian)
            <input value={f.consent_by ?? ""} onChange={(e) => set({ consent_by: e.target.value })} placeholder="e.g. Parent: R. Rao" />
          </label>
          <p className="muted small">Face photos can't be added until consent is recorded.</p>
        </fieldset>
        <ErrorNote error={act.error} />
        <div className="row end">
          <button type="button" onClick={onClose}>Cancel</button>
          <button className="primary" disabled={act.busy}>{person ? "Save" : "Add person"}</button>
        </div>
      </form>
    </Modal>
  );
}

function ImportPeople({ onClose }: { onClose: () => void }) {
  const [csv, setCsv] = useState<File | null>(null);
  const [photos, setPhotos] = useState<File[]>([]);
  const [result, setResult] = useState<ImportResult | null>(null);
  const act = useAction();

  return (
    <Modal title="Import people" onClose={onClose}>
      <p className="muted small">
        A CSV (UTF-8) with the columns <code>employee_code, name</code> and optionally{" "}
        <code>group, person_type, department, consent_given, consent_by</code>. Classes that don't exist yet are created.
        Photos are matched by file name: <code>S1001.jpg</code>, <code>S1001_2.jpg</code>… and are only added for people
        whose consent is recorded.
      </p>
      <div className="form">
        <label>CSV file<input type="file" accept=".csv,text/csv" onChange={(e) => setCsv(e.target.files?.[0] ?? null)} /></label>
        <label>Photos (optional)<input type="file" accept="image/*" multiple onChange={(e) => setPhotos(Array.from(e.target.files ?? []))} /></label>
      </div>
      <ErrorNote error={act.error} />
      {result && (
        <div className="ok">
          Created {result.created}, updated {result.updated}, added {result.faces_added} face photo(s).
          {[...result.errors, ...result.warnings].length > 0 && (
            <ul className="issues">{[...result.errors, ...result.warnings].map((m, i) => <li key={i}>{m}</li>)}</ul>
          )}
        </div>
      )}
      <div className="row end">
        <button onClick={onClose}>{result ? "Done" : "Cancel"}</button>
        <button className="primary" disabled={!csv || act.busy}
          onClick={async () => { const r = await act.run(() => api.importPeople(csv!, photos)); if (r) setResult(r); }}>
          {act.busy ? "Importing…" : "Import"}
        </button>
      </div>
    </Modal>
  );
}

function PersonPanel({ person, groups, onClose }: { person: Person; groups: Group[]; onClose: () => void }) {
  const [p, setP] = useState(person);
  const [editing, setEditing] = useState(false);
  const [capturing, setCapturing] = useState(false);
  const faces = useAsync(() => api.faces(person.id), [person.id]);
  const [msg, setMsg] = useState<string | null>(null);
  const act = useAction();

  async function upload(files: FileList | null) {
    if (!files?.length) return;
    setMsg(null);
    act.setError(null);
    try {
      setMsg(enrolMessage(await api.uploadFaces(p.id, Array.from(files))));
      faces.reload();
    } catch (e) {
      act.setError(errorText(e));
    }
  }

  return (
    <Modal title={p.name} onClose={onClose}>
      <p className="muted">
        ID {p.employee_code} · {p.person_type === "staff" ? "Staff" : "Student"}{p.group_name ? ` · ${p.group_name}` : ""}
        <button className="link" style={{ marginLeft: 8 }} onClick={() => setEditing(true)}>Edit</button>
      </p>
      <p className={p.consent_given ? "small" : "warn-note"}>
        {p.consent_given
          ? `Consent recorded${p.consent_by ? ` (${p.consent_by})` : ""}${p.consent_at ? ` on ${p.consent_at.slice(0, 10)}` : ""}.`
          : "No consent recorded: face photos can't be added. Edit the person to record it."}
      </p>

      <h3>Face photos</h3>
      <p className="muted small">
        3–5 photos: face clearly visible and large, even light, no sunglasses or mask, slightly different angles.
        Each photo is checked; unusable ones are rejected with the reason.
      </p>
      <div className="photos">
        {faces.data?.map((f) => (
          <div key={f.id} className="photo">
            {f.has_photo ? <AuthPhoto personId={p.id} faceId={f.id} /> : <div className="photo-placeholder" title="Photo not kept" />}
            <button className="link danger" onClick={() => act.run(async () => { await api.deleteFace(p.id, f.id); faces.reload(); })}>
              Remove
            </button>
          </div>
        ))}
        <label className={`photo upload ${!p.consent_given ? "busy" : ""}`}>
          + Upload
          <input type="file" accept="image/*" multiple hidden disabled={!p.consent_given} onChange={(e) => upload(e.target.files)} />
        </label>
        <button className="photo upload" disabled={!p.consent_given} onClick={() => setCapturing(true)}>Use camera</button>
      </div>
      {msg && <div className="ok">{msg}</div>}
      <ErrorNote error={act.error ?? faces.error} />

      <div className="row space">
        <div className="row">
          <button onClick={() => act.run(async () => setP(await api.updatePerson(p.id, { active: !p.active })))}>
            {p.active ? "Mark inactive" : "Mark active"}
          </button>
          <button onClick={() => act.run(async () => download(await api.exportPerson(p.id), `person_${p.employee_code}.json`))}>
            Export data
          </button>
        </div>
        <button className="danger" onClick={() => {
          if (confirm(`Delete ${p.name}, their face photos and all their attendance history? This can't be undone.`))
            act.run(async () => { await api.deletePerson(p.id); onClose(); });
        }}>Delete person</button>
      </div>

      {editing && (
        <PersonForm person={p} groups={groups} onClose={() => setEditing(false)}
          onSaved={(np) => { setP(np); setEditing(false); }} />
      )}
      {capturing && (
        <CaptureFaces personId={p.id} name={p.name} onClose={() => setCapturing(false)}
          onDone={(r) => { setCapturing(false); setMsg(enrolMessage(r)); faces.reload(); }} />
      )}
    </Modal>
  );
}
