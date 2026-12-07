// GitHub's device flow has no link that carries the code, so the QR code opens the page where it is typed in.
import { Focusable, Navigation } from "@decky/ui";
import { useEffect } from "react";
import { FaGithub } from "react-icons/fa";
import { cancelGithubSignin, startGithubSignin } from "../../api";
import { useTransparentHeader } from "../../steam";
import { useBackendState } from "../../state";
import { BIG_PAGE, Busy, Check, column, Line, PRIMARY, SetupButton, T } from "../kit/big";
import { Guard } from "../kit/guard";
import { QrCode } from "../kit/qr";

function SignIn() {
  useTransparentHeader();
  const github = useBackendState()?.github;
  const signin = github?.signin;
  const start = () => void startGithubSignin().catch(() => {});
  useEffect(() => {
    start();
    return () => void cancelGithubSignin().catch(() => {});
  }, []);
  useEffect(() => {
    if (signin?.status !== "approved") return undefined;
    const t = setTimeout(() => Navigation.NavigateBack(), 1200);
    return () => clearTimeout(t);
  }, [signin?.status]);

  const url = signin?.verification_url ?? "";
  const waiting = signin?.status === "waiting";
  const done = signin?.status === "approved";
  const problem = signin?.status === "expired" ? "That code ran out." : signin?.status === "denied" ? "Sign-in was declined." : signin?.status === "error" ? signin.error : "";
  return (
    <Focusable style={{ ...BIG_PAGE, display: "grid", gridTemplateColumns: "1fr 1fr", alignItems: "center", gap: 64 }}>
      <div style={{ ...column, gap: 34 }}>
        <div style={{ ...T.title, display: "flex", alignItems: "center", gap: 16 }}><FaGithub style={{ flex: "0 0 auto" }} />Sign in to GitHub</div>
        <div style={T.body}>Emulator updates come from GitHub. GitHub will rate limit emulator updates unless signed in.</div>
        <div>
          {done
            ? <Line icon={<Check />} style={T.white}>Signed in as {github?.user}.</Line>
            : problem
              ? <div style={T.white}>{problem}</div>
              : <Line icon={<Busy />} style={T.body}>Waiting for GitHub…</Line>}
        </div>
        {problem && <div><SetupButton small primary onClick={start}>Get a new code</SetupButton></div>}
      </div>
      <div style={{ ...column, alignItems: "center", textAlign: "center", gap: 22, opacity: waiting ? 1 : 0.25 }}>
        <div className={PRIMARY} style={{ lineHeight: 0, width: 300, height: 300 }}>{url && <QrCode value={url} size={300} />}</div>
        <div style={{ ...T.desc, fontSize: 17 }}>
          No camera? Open <span style={T.white}>{url.replace(/^https?:\/\//, "") || "github.com/login/device"}</span> and enter
        </div>
        <div style={{ fontSize: 36, fontWeight: 700, letterSpacing: "0.14em", color: "#f1f2f3", fontVariantNumeric: "tabular-nums", minHeight: 50 }}>
          {waiting ? signin?.user_code : ""}
        </div>
      </div>
    </Focusable>
  );
}

export function GitHubSigninPage() {
  return <Guard what="GitHub sign-in"><SignIn /></Guard>;
}
