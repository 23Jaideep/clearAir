import { useId, useState, type FormEvent } from "react";
import { RADIUS_OPTIONS, validateForm, type FormErrors, type FormValues } from "./logic";

export function SearchForm({ initial, nowMs, busy, onSearch }: {
  initial: FormValues; nowMs: number; busy: boolean; onSearch: (v: FormValues) => void;
}) {
  const [values, setValues] = useState<FormValues>(initial);
  const [errors, setErrors] = useState<FormErrors>({});
  const id = useId();

  const set = <K extends keyof FormValues>(k: K, v: FormValues[K]) => {
    setValues((s) => ({ ...s, [k]: v }));
    if (errors[k]) setErrors((e) => ({ ...e, [k]: undefined }));
  };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const found = validateForm(values, nowMs);
    setErrors(found);
    if (Object.keys(found).length === 0) onSearch({ ...values, location: values.location.trim() });
    else document.getElementById(`${id}-${Object.keys(found)[0]}`)?.focus();
  };

  const field = (k: keyof FormValues) => ({
    id: `${id}-${k}`,
    "aria-invalid": errors[k] ? true : undefined,
    "aria-describedby": errors[k] ? `${id}-${k}-err` : undefined,
  });
  const err = (k: keyof FormValues) =>
    errors[k] ? <span className="field__error" id={`${id}-${k}-err`}>{errors[k]}</span> : null;

  return (
    <form className="finder-form card" onSubmit={submit} noValidate aria-label="Find a ground">
      <div className="field field--location">
        <label htmlFor={`${id}-location`}>Location</label>
        <input {...field("location")} type="text" autoComplete="off" placeholder="Area, landmark or address in India"
               value={values.location} onChange={(e) => set("location", e.target.value)} />
        {err("location")}
      </div>
      <div className="field">
        <label htmlFor={`${id}-date`}>Date</label>
        <input {...field("date")} type="date" value={values.date} onChange={(e) => set("date", e.target.value)} />
        {err("date")}
      </div>
      <div className="field">
        <label htmlFor={`${id}-start`}>Start</label>
        <input {...field("start")} type="time" step={900} value={values.start} onChange={(e) => set("start", e.target.value)} />
        {err("start")}
      </div>
      <div className="field">
        <label htmlFor={`${id}-end`}>End</label>
        <input {...field("end")} type="time" step={900} value={values.end} onChange={(e) => set("end", e.target.value)} />
        {err("end")}
      </div>
      <div className="field">
        <label htmlFor={`${id}-radius`}>Radius</label>
        <select {...field("radius")} value={values.radius} onChange={(e) => set("radius", Number(e.target.value))}>
          {RADIUS_OPTIONS.map((r) => <option key={r} value={r}>{r} km</option>)}
        </select>
        {err("radius")}
      </div>
      <div className="field field--submit">
        <button type="submit" className="button" disabled={busy}>{busy ? "Searching…" : "Find grounds"}</button>
      </div>
    </form>
  );
}
