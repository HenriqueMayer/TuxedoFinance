import { useState } from "react";
import { type Category, useSaveCategory } from "../data/ledger";
import { useMessages } from "../i18n";
import { fieldMessages, formMessage } from "../lib/errors";
import { Field } from "../ui/Field";
import { Select } from "../ui/Select";
import { autofocus } from "../ui/Window";
import { categoryChoices } from "./entry";
import { Alert } from "./wallet";

/** Create a category beside the field that needs it. `onCreated` receives its number. */
export function NewCategory(props: {
  name: string;
  kind: "INCOME" | "EXPENSE";
  /** The categories that the new one can go inside. */
  parents: Category[];
  all: Category[];
  onCreated: (id: number) => void;
  onCancel: () => void;
}) {
  const t = useMessages();
  const create = useSaveCategory();
  const [name, setName] = useState(props.name);
  const [parent, setParent] = useState("");

  function add() {
    if (name.trim() === "" || create.isPending) return;
    create.mutate(
      { name, transaction_type: props.kind, parent_id: parent ? Number(parent) : null },
      { onSuccess: (created) => props.onCreated(created.id) },
    );
  }

  return (
    <div className="grid gap-2 rounded-(--radius-control) bg-sheet p-3">
      <div className="flex flex-wrap items-end gap-3">
        <Field label={t.categories.newName} className="flex-1 basis-40">
          {(control) => (
            <input
              {...control}
              {...autofocus}
              className="field"
              value={name}
              maxLength={100}
              autoComplete="off"
              onChange={(event) => setName(event.target.value)}
              onKeyDown={(event) => {
                if (event.key !== "Enter") return;
                event.preventDefault();
                add();
              }}
            />
          )}
        </Field>
        <Field label={t.categories.parent} className="flex-1 basis-40">
          {(control) => (
            <Select
              {...control}
              value={parent}
              onChange={setParent}
              empty={t.categories.none}
              options={categoryChoices(props.parents, props.all)}
            />
          )}
        </Field>
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <button
          type="button"
          className="button-primary"
          disabled={create.isPending || name.trim() === ""}
          onClick={add}
        >
          {t.categories.create}
        </button>
        <button type="button" className="action" onClick={props.onCancel}>
          {t.common.cancel}
        </button>
      </div>
      <Alert message={formMessage(create.error, t) ?? fieldMessages(create.error, "name")[0]} />
    </div>
  );
}
