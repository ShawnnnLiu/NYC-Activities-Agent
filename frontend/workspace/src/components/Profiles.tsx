import { ChevronDown, Database, Plus } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent } from "react";
import {
  ageBandLabels, ApiError, deleteProfile, eligibilityLabels, getProfile, listProfiles, putProfile,
  type AgeBand, type Eligibility, type Profile, type ProfileSummary, type ProfileUpdates,
} from "@/lib/api";
import { Button } from "./ui/button";
import { Input } from "./ui/input";

const eligibilityOptions = Object.keys(eligibilityLabels) as Eligibility[];
const ageBands = Object.keys(ageBandLabels) as AgeBand[];
const sharedNotice = "Profiles are shared within this planner.";

function profileError(error: unknown, fallback: string) {
  if (!(error instanceof ApiError)) return fallback;
  if (error.status === 404) return "This saved profile is no longer available.";
  if (error.status === 400) return error.message;
  if (error.status === 422 && Array.isArray(error.detail)) {
    const fields = error.detail.flatMap((issue: { loc?: unknown } | null) => Array.isArray(issue?.loc) ? issue.loc : []);
    if (fields.includes("display_name")) return "Enter a valid display name.";
    if (fields.includes("updates")) return "Check the saved memory fields and try again.";
    if (fields.includes("profile_id")) return "Choose an available profile and try again.";
  }
  return fallback;
}

function ProfilePreview({ profile }: { profile: Profile }) {
  const rows = [
    ["Discount eligibility", profile.flags.map((flag) => eligibilityLabels[flag]).join(", ")],
    ["Age band", profile.age_band === "unknown" ? "" : ageBandLabels[profile.age_band]],
    ["Interests", profile.interests.join(", ")],
    ["Saved starting point", profile.home_text ?? ""],
  ].filter(([, value]) => value);
  return rows.length ? (
    <dl className="profile-facts">
      {rows.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
    </dl>
  ) : <p className="profile-note">No trip information saved yet.</p>;
}

export function ProfilePicker({ id, onSelect, profile, onProfileChange, busy, savingMemory, onCreating, onSaving }: {
  id: string | null;
  onSelect: (id: string | null) => void;
  profile: Profile | null;
  onProfileChange: (profile: Profile | null) => void;
  busy: boolean;
  savingMemory: boolean;
  onCreating: (creating: boolean) => void;
  onSaving: (saving: boolean) => void;
}) {
  const [profiles, setProfiles] = useState<ProfileSummary[]>([]);
  const [listError, setListError] = useState<string | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [createError, setCreateError] = useState<string | null>(null);
  const [refresh, setRefresh] = useState(0);
  const [creating, setCreating] = useState(false);
  const [saving, setSaving] = useState(false);
  const [name, setName] = useState("");
  const [deleted, setDeleted] = useState(false);
  const previewRead = useRef<AbortController | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    listProfiles(controller.signal).then(({ profiles }) => {
      if (!controller.signal.aborted) {
        setProfiles(profiles);
        setListError(null);
      }
    }).catch((error: unknown) => {
      if (!controller.signal.aborted) setListError(profileError(error, "Could not load the saved profiles."));
    });
    return () => controller.abort();
  }, [refresh]);

  useEffect(() => {
    if (!id) return;
    const controller = new AbortController();
    previewRead.current = controller;
    getProfile(id, controller.signal).then((saved) => {
      if (!controller.signal.aborted) {
        onProfileChange(saved);
        setPreviewError(null);
      }
    }).catch((error: unknown) => {
      if (!controller.signal.aborted) {
        onProfileChange(null);
        setPreviewError(profileError(error, "Could not load saved memory."));
      }
    });
    return () => controller.abort();
  }, [id, refresh, onProfileChange]);

  function showCreate(show: boolean) {
    setCreating(show);
    onCreating(show);
    setName("");
    setCreateError(null);
    if (show) setDeleted(false);
  }

  function acceptSavedProfile(saved: Profile) {
    previewRead.current?.abort();
    setProfiles((current) => [...current.filter((item) => item.id !== saved.id), saved]
      .sort((a, b) => a.display_name.localeCompare(b.display_name)));
    onProfileChange(saved);
    setPreviewError(null);
  }

  async function create() {
    if (saving || !name.trim()) return;
    setSaving(true);
    setCreateError(null);
    try {
      const random = crypto.getRandomValues(new Uint8Array(16));
      const newId = Array.from(random, (byte) => byte.toString(16).padStart(2, "0")).join("");
      const saved = await putProfile(newId, { display_name: name.trim() });
      acceptSavedProfile(saved);
      onSelect(saved.id);
      showCreate(false);
    } catch (error) {
      setCreateError(profileError(error, "Could not create the profile. Try again."));
    } finally {
      setSaving(false);
    }
  }

  return (
    <fieldset disabled={busy || saving} className="setup-section profile-setup">
      <legend>Profile</legend>
      <div className="profile-picker-row">
        <div className="select-wrap">
          <select aria-label="Planning profile" className="field-control" value={id ?? ""} disabled={savingMemory}
            onChange={(event) => {
              previewRead.current?.abort();
              onProfileChange(null);
              setPreviewError(null);
              setDeleted(false);
              onSelect(event.target.value || null);
            }}>
            <option value="">Guest</option>
            {id && !profiles.some((item) => item.id === id) && <option value={id}>Unavailable profile</option>}
            {profiles.map((item) => <option key={item.id} value={item.id}>{item.display_name}</option>)}
          </select>
          <ChevronDown size={15} aria-hidden="true" />
        </div>
        {!creating && <Button size="sm" variant="outline" disabled={savingMemory} onClick={() => showCreate(true)}><Plus /> Create profile</Button>}
      </div>
      <p className="profile-note">A linked profile can remember eligibility, age band, and interests from conversations for future trips. {sharedNotice}</p>
      {creating && (
        <div className="profile-edit">
          <div className="field-group">
            <label htmlFor="new-profile-name">Display name</label>
            <Input id="new-profile-name" maxLength={80} value={name} onChange={(event) => setName(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter") {
                  event.preventDefault();
                  if (!event.nativeEvent.isComposing) void create();
                }
              }} />
          </div>
          <div className="profile-actions">
            <Button size="sm" variant="outline" onClick={() => showCreate(false)}>Cancel</Button>
            <Button size="sm" disabled={saving || !name.trim()} onClick={() => void create()}>
              {saving ? "Creating…" : "Save new profile"}
            </Button>
          </div>
          {createError && <p className="error-message" role="alert">{createError}</p>}
        </div>
      )}
      {(listError || (id && previewError)) && (
        <div>
          {listError && <p className="error-message" role="alert">{listError}</p>}
          {id && previewError && <p className="error-message" role="alert">{previewError}</p>}
          <Button size="sm" variant="ghost" disabled={savingMemory} onClick={() => setRefresh((value) => value + 1)}>Retry profile lookup</Button>
        </div>
      )}
      {deleted && <p className="profile-note" role="status">Profile deleted. Guest is selected.</p>}
      {id && profile?.id === id && !previewError && (
        <>
          <div className="profile-setup-preview"><ProfilePreview profile={profile} /></div>
          {!creating && <SavedMemory key={id} id={id} inSetup tripBusy={busy} onSaved={acceptSavedProfile}
            onBusy={onSaving} onDelete={() => {
              previewRead.current?.abort();
              setProfiles((current) => current.filter((item) => item.id !== id));
              onProfileChange(null);
              onSelect(null);
              setDeleted(true);
            }} />}
        </>
      )}
    </fieldset>
  );
}

function SavedMemoryForm({ profile, saving, disabled, onSave, onCancel }: {
  profile: Profile;
  saving: boolean;
  disabled: boolean;
  onSave: (body: { display_name?: string; updates: ProfileUpdates }) => void;
  onCancel: () => void;
}) {
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (disabled) return;
    const fields = new FormData(event.currentTarget);
    const name = String(fields.get("display_name")).trim();
    const flags = fields.getAll("flags") as Eligibility[];
    const age = fields.get("age_band") as AgeBand;
    const interests = String(fields.get("interests")).split("\n").map((item) => item.trim()).filter(Boolean);
    const updates: ProfileUpdates = {};
    const addedFlags = flags.filter((flag) => !profile.flags.includes(flag));
    const removedFlags = profile.flags.filter((flag) => !flags.includes(flag));
    if (addedFlags.length) updates.add_flags = addedFlags;
    if (removedFlags.length) updates.remove_flags = removedFlags;
    if (age !== profile.age_band) updates.age_band = age;
    const interestsByCase = new Set(interests.map((item) => item.toLowerCase()));
    const savedByCase = new Set(profile.interests.map((item) => item.toLowerCase()));
    const addedInterests = interests.filter((item) => !savedByCase.has(item.toLowerCase()));
    const removedInterests = profile.interests.filter((item) => !interestsByCase.has(item.toLowerCase()));
    if (addedInterests.length) updates.add_interests = addedInterests;
    if (removedInterests.length) updates.remove_interests = removedInterests;
    if (fields.has("clear_home")) {
      updates.home_text = null;
      updates.home_neighborhood_id = null;
    }
    onSave({ ...(name === profile.display_name ? {} : { display_name: name }), updates });
  }

  return (
    <form onSubmit={submit}>
      <fieldset disabled={disabled} className="profile-edit">
        <div className="field-pair">
          <div className="field-group">
            <label htmlFor="saved-profile-name">Display name</label>
            <Input id="saved-profile-name" name="display_name" required maxLength={80} defaultValue={profile.display_name} />
          </div>
          <div className="field-group">
            <label htmlFor="saved-age-band">Age band</label>
            <select className="field-control" id="saved-age-band" name="age_band" defaultValue={profile.age_band}>
              {ageBands.map((band) => <option key={band} value={band}>{ageBandLabels[band]}</option>)}
            </select>
          </div>
        </div>
        <fieldset className="profile-flags">
          <legend>Saved discount eligibility</legend>
          <div className="eligibility-list">
            {eligibilityOptions.map((flag) => (
              <label key={flag} className="check-label">
                <input type="checkbox" name="flags" value={flag} defaultChecked={profile.flags.includes(flag)} />
                {eligibilityLabels[flag]}
              </label>
            ))}
          </div>
        </fieldset>
        <div className="field-group">
          <label htmlFor="saved-interests">Interests, one per line</label>
          <textarea className="field-control" id="saved-interests" name="interests" rows={3} defaultValue={profile.interests.join("\n")} />
        </div>
        {(profile.home_text || profile.home_neighborhood_id) && (
          <label className="check-label">
            <input type="checkbox" name="clear_home" />
            Clear saved starting point{profile.home_text ? ` · ${profile.home_text}` : ""}
          </label>
        )}
        <div className="profile-actions">
          <Button size="sm" variant="outline" onClick={onCancel}>Cancel</Button>
          <Button size="sm" type="submit">{saving ? "Saving…" : "Save memory"}</Button>
        </div>
      </fieldset>
    </form>
  );
}

export function SavedMemory({ id, revision, tripBusy, onDelete, onBusy, onSaved, inSetup = false }: {
  id: string;
  revision?: string;
  tripBusy: boolean;
  onDelete: () => void;
  onBusy: (busy: boolean) => void;
  onSaved?: (profile: Profile) => void;
  inSetup?: boolean;
}) {
  const [profile, setProfile] = useState<Profile | null>(null);
  const [draft, setDraft] = useState<Profile | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState("");
  const [refresh, setRefresh] = useState(0);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const profileRead = useRef<AbortController | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    profileRead.current = controller;
    getProfile(id, controller.signal).then((saved) => {
      if (controller.signal.aborted) return;
      setProfile(saved);
      setError(null);
    }).catch((reason: unknown) => {
      if (controller.signal.aborted) return;
      setError(profileError(reason, "Could not load saved memory. Reopen this panel to retry."));
      if (reason instanceof ApiError && reason.status === 404) {
        setProfile(null);
        setDraft(null);
        setConfirmDelete(false);
      }
    }).finally(() => {
      if (!controller.signal.aborted) setLoading(false);
    });
    return () => controller.abort();
  }, [id, revision, refresh]);

  async function update(body?: { display_name?: string; updates: ProfileUpdates }) {
    if (saving || tripBusy || loading) return;
    profileRead.current?.abort();
    setSaving(true);
    onBusy(true);
    setError(null);
    setStatus("");
    try {
      if (body) {
        if (body.display_name !== undefined || Object.keys(body.updates).length) {
          // The API uses an upsert. Check that an externally removed profile still exists.
          await getProfile(id);
          const saved = await putProfile(id, body);
          setProfile(saved);
          onSaved?.(saved);
          setStatus("Saved memory updated.");
        }
        setDraft(null);
      } else {
        await deleteProfile(id);
        onDelete();
      }
    } catch (reason) {
      setError(profileError(reason, body ? "Could not save memory. Try again." : "Could not delete the profile. Try again."));
      if (reason instanceof ApiError && reason.status === 404) {
        setProfile(null);
        setDraft(null);
        setConfirmDelete(false);
      }
    } finally {
      setSaving(false);
      onBusy(false);
    }
  }

  return (
    <details className={`saved-memory${inSetup ? " saved-memory--setup" : ""}`} onToggle={(event) => {
      if (event.currentTarget.open && !saving) {
        setLoading(true);
        setRefresh((value) => value + 1);
      }
    }}>
      <summary className="toolbar-action"><Database size={15} aria-hidden="true" /> Saved memory</summary>
      <section className="saved-memory-panel" aria-label="Saved memory">
        <h2>{profile?.display_name ?? "Saved memory"}</h2>
        <p className="profile-note">{sharedNotice} {inSetup
          ? "Saved edits apply when you start a new trip."
          : "Saved edits apply to future trips. To change this trip, message the assistant."}</p>
        {error && <p className="error-message" role="alert">{error}</p>}
        {status && <p className="profile-note" role="status">{status}</p>}
        {loading && !profile && <p className="profile-note" role="status">Loading saved memory…</p>}
        {draft ? (
          <SavedMemoryForm profile={draft} disabled={saving || tripBusy || loading} saving={saving}
            onSave={(body) => void update(body)} onCancel={() => setDraft(null)} />
        ) : profile && (
          <>
            <ProfilePreview profile={profile} />
            {confirmDelete ? (
              <div className="profile-edit">
                <p className="profile-note">Delete this saved profile? Existing trip sessions, plans, and transcripts will be kept.</p>
                <div className="profile-actions">
                  <Button size="sm" variant="outline" disabled={saving} onClick={() => setConfirmDelete(false)}>Cancel</Button>
                  <Button size="sm" variant="outline" className="profile-delete" disabled={saving || tripBusy || loading}
                    onClick={() => void update()}>{saving ? "Deleting…" : "Confirm deletion"}</Button>
                </div>
              </div>
            ) : (
              <div className="profile-actions">
                <Button size="sm" variant="outline" disabled={loading || tripBusy} onClick={() => setConfirmDelete(true)}>Delete profile</Button>
                <Button size="sm" variant="outline" disabled={loading || tripBusy} onClick={() => setDraft(profile)}>Edit memory</Button>
              </div>
            )}
          </>
        )}
      </section>
    </details>
  );
}
