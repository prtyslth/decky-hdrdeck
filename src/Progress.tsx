import { Field, PanelSectionRow, ProgressBar } from "@decky/ui";

interface Props {
  /** What is happening; wraps onto more lines if it is long. */
  label: string;
  /** 0..1, or null/undefined for an indeterminate bar. */
  fraction?: number | null;
}

/**
 * A progress row: the text as the Field's label, the bare bar below it at the
 * row's full width. (ProgressBarWithInfo lays its text out next to the bar,
 * which pushes the bar past the edge of the Quick Access Menu.)
 */
export function Progress({ label, fraction }: Props) {
  const known = typeof fraction === "number";
  return (
    <PanelSectionRow>
      <Field label={label} childrenLayout="below" childrenContainerWidth="max">
        <ProgressBar indeterminate={!known} nProgress={known ? Math.round(fraction * 100) : undefined} />
      </Field>
    </PanelSectionRow>
  );
}
