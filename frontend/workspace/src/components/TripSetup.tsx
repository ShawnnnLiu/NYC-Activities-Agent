import { ChevronDown, MapPin, Plus, SlidersHorizontal, X } from "lucide-react";
import { useId, useState, type FormEvent, type ReactNode } from "react";
import { eligibilityLabels, type Eligibility, type Profile } from "@/lib/api";
import { type Presets } from "@/lib/presets";
import { Button } from "./ui/button";
import { Checkbox } from "./ui/checkbox";
import { Input } from "./ui/input";
import { Window } from "./Window";
import { ProfilePicker } from "./Profiles";

function Select({ id, value, onChange, children }: {
  id: string; value: string; onChange: (value: string) => void; children: ReactNode;
}) {
  return (
    <div className="select-wrap">
      <select id={id} className="field-control" value={value} onChange={(event) => onChange(event.target.value)}>
        {children}
      </select>
      <ChevronDown size={15} aria-hidden="true" />
    </div>
  );
}

export function TripSetup({ presets, onChange, onStart, busy, error, profileId, onProfileSelect }: {
  presets: Presets;
  onChange: (presets: Presets) => void;
  onStart: (presets: Presets) => void;
  busy: boolean;
  error: string | null;
  profileId: string | null;
  onProfileSelect: (id: string | null) => void;
}) {
  const [creatingProfile, setCreatingProfile] = useState(false);
  const [savingProfile, setSavingProfile] = useState(false);
  const [profile, setProfile] = useState<Profile | null>(null);
  const formId = useId();
  const selectedProfile = profile?.id === profileId ? profile : null;
  const savedStart = selectedProfile?.home_neighborhood_id ? selectedProfile.home_text : null;
  const additionalEligibility = (Object.keys(eligibilityLabels) as Eligibility[])
    .filter((flag) => !selectedProfile?.flags.includes(flag));
  function update<K extends keyof Presets>(field: K, value: Presets[K]) {
    onChange({ ...presets, [field]: value });
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!busy && !creatingProfile && !savingProfile) {
      onStart({ ...presets, eligibility: presets.eligibility.filter((flag) => additionalEligibility.includes(flag)) });
    }
  }

  return (
    <Window title="Trip setup" icon={SlidersHorizontal} className="setup-window">
      <div className="setup-form">
        <div className="panel-scroll setup-fields">
          <p className="setup-description">All fields are optional. The assistant can ask for anything missing.</p>
          <ProfilePicker id={profileId} onSelect={onProfileSelect} profile={selectedProfile} onProfileChange={setProfile}
            busy={busy} savingMemory={savingProfile} onCreating={setCreatingProfile} onSaving={setSavingProfile} />
          <form id={formId} onSubmit={submit}>
            <fieldset disabled={busy} className="setup-section">
              <legend>Dates and hours</legend>
              <div className="date-list">
                {presets.dates.map((value, index) => (
                  <div className="date-row" key={index}>
                    <div className="date-field">
                      <Input
                        type="date" aria-label={`Date ${index + 1}`} value={value}
                        onChange={(event) => update("dates", presets.dates.map((date, i) => i === index ? event.target.value : date))}
                      />
                    </div>
                    {index > 0 && (
                      <Button variant="ghost" size="icon" aria-label={`Remove date ${index + 1}`}
                        onClick={() => update("dates", presets.dates.filter((_, i) => i !== index))}>
                        <X />
                      </Button>
                    )}
                  </div>
                ))}
                {presets.dates.length < 3 && (
                  <Button variant="ghost" size="sm" className="add-date justify-self-start"
                    onClick={() => update("dates", [...presets.dates, ""])}>
                    <Plus /> Add date
                  </Button>
                )}
              </div>
              <div className="field-pair">
                <div className="field-group">
                  <label htmlFor="start-time">Available from</label>
                  <Input id="start-time" type="time" value={presets.startTime}
                    onChange={(event) => update("startTime", event.target.value)} />
                </div>
                <div className="field-group">
                  <label htmlFor="end-time">Available until</label>
                  <Input id="end-time" type="time" value={presets.endTime}
                    onChange={(event) => update("endTime", event.target.value)} />
                </div>
              </div>
            </fieldset>

            <fieldset disabled={busy} className="setup-section">
              <legend>Place and party</legend>
              <div className="field-pair place-fields">
                <div className="field-group">
                  <label htmlFor="starting-location">Starting location</label>
                  <div className="location-field">
                    <MapPin size={16} aria-hidden="true" />
                    <Input id="starting-location" placeholder="e.g. Union Square" maxLength={180}
                      aria-describedby={savedStart ? "saved-start-hint" : undefined}
                      value={presets.start} onChange={(event) => update("start", event.target.value)} />
                  </div>
                  {savedStart && <p id="saved-start-hint" className="profile-note">
                    Your saved starting point, {savedStart}, is used unless you provide a different starting location.
                  </p>}
                </div>
                <div className="field-group">
                  <label htmlFor="party-size">Party size</label>
                  <Select id="party-size" value={presets.partySize} onChange={(value) => update("partySize", value)}>
                    <option value="">Optional</option>
                    {Array.from({ length: 10 }, (_, index) => (
                      <option value={index + 1} key={index}>{index + 1} {index === 0 ? "person" : "people"}</option>
                    ))}
                  </Select>
                </div>
              </div>
            </fieldset>

            <fieldset disabled={busy} className="setup-section">
              <legend>Budget</legend>
              <div className="budget-fields">
                <div className="field-group">
                  <label htmlFor="budget">Amount in USD</label>
                  <div className="money-field">
                    <span aria-hidden="true">$</span>
                    <Input id="budget" type="number" inputMode="decimal" min="0" step="0.01" placeholder="0.00"
                      disabled={presets.noLimit} value={presets.budget} onChange={(event) => update("budget", event.target.value)} />
                  </div>
                </div>
                <label className="check-label budget-check">
                  <Checkbox checked={presets.noLimit} onCheckedChange={(checked) => update("noLimit", checked === true)} />
                  No spending limit
                </label>
              </div>
              {presets.budget !== "" && !presets.noLimit && (
                <div className="field-pair">
                  <div className="field-group">
                    <label htmlFor="budget-scope">Budget scope</label>
                    <Select id="budget-scope" value={presets.scope}
                      onChange={(value) => update("scope", value as Presets["scope"])}>
                      <option value="">Choose scope</option>
                      <option value="group">Shared by the group</option>
                      <option value="per_person">Per person</option>
                    </Select>
                  </div>
                  <div className="field-group">
                    <label htmlFor="budget-period">Budget period</label>
                    <Select id="budget-period" value={presets.period}
                      onChange={(value) => update("period", value as Presets["period"])}>
                      <option value="">Choose period</option>
                      <option value="trip">Whole trip</option>
                      <option value="per_day">Per day</option>
                    </Select>
                  </div>
                </div>
              )}
            </fieldset>

            <fieldset disabled={busy} className="setup-section">
              <legend>{profileId ? "Additional discount eligibility" : "Discount eligibility"}</legend>
              {profileId && <p className="profile-note">Saved eligibility is included automatically. {additionalEligibility.length
                ? "Check any additional discounts you qualify for." : "All supported eligibility flags are already saved."}</p>}
              <div className="eligibility-list">
                {additionalEligibility.map((flag) => (
                  <label className="check-label" key={flag}>
                    <Checkbox checked={presets.eligibility.includes(flag)} onCheckedChange={(checked) => update(
                      "eligibility",
                      checked === true ? [...presets.eligibility, flag] : presets.eligibility.filter((item) => item !== flag),
                    )} />
                    {eligibilityLabels[flag]}
                  </label>
                ))}
              </div>
            </fieldset>
          </form>
        </div>
        <footer className="setup-footer">
          {error && <p role="alert" className="error-message">{error}</p>}
          <Button type="submit" form={formId} disabled={busy || creatingProfile || savingProfile}>
            {busy ? "Starting…" : "Start planning"}
          </Button>
        </footer>
      </div>
    </Window>
  );
}
