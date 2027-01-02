import { type InputHTMLAttributes, useState } from "react";
import { useMessages } from "../i18n";
import { EyeIcon, EyeOffIcon } from "./icons";

/** A password or a secret key: hidden at first, with a button that shows what was typed. */
export function PasswordInput(props: Omit<InputHTMLAttributes<HTMLInputElement>, "type">) {
  const t = useMessages();
  const [shown, setShown] = useState(false);
  return (
    <div className="relative">
      <input
        spellCheck={false}
        autoCapitalize="off"
        {...props}
        type={shown ? "text" : "password"}
        className="field w-full pr-12"
      />
      <button
        type="button"
        className="absolute inset-y-0 right-0 grid w-12 cursor-pointer place-items-center rounded-(--radius-control) text-muted hover:text-ink"
        aria-label={shown ? t.common.hideTyped : t.common.showTyped}
        onClick={() => setShown(!shown)}
      >
        {shown ? <EyeOffIcon /> : <EyeIcon />}
      </button>
    </div>
  );
}
