"use client";

import { GoogleLogin, GoogleOAuthProvider } from "@react-oauth/google";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Alert } from "@/components/ui/Alert";
import { BrandLogo } from "@/components/ui/BrandLogo";
import { api, ApiError } from "@/lib/api";

export default function LoginPage() {
  const router = useRouter();
  const [error, setError] = useState<string | null>(null);

  async function onCredential(credential: string) {
    try {
      await api("/auth/google", { method: "POST", body: JSON.stringify({ credential }) });
      router.replace("/");
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Login failed");
    }
  }

  return (
    <main className="flex min-h-dvh flex-col items-center justify-center gap-4 bg-sunken px-4 py-8">
      <div className="w-full max-w-[400px] rounded-lg bg-canvas p-6 shadow-raised sm:p-10">
        <div className="flex flex-col items-start gap-4">
          <BrandLogo className="h-7" />
          <h1 className="font-serif text-display font-semibold text-ink">CRTC Proceeding Copilot</h1>
          <p className="text-ui text-ink-2">
            Answers about CRTC proceedings, cited to the documents on the public record.
          </p>
          <GoogleOAuthProvider clientId={process.env.NEXT_PUBLIC_GOOGLE_CLIENT_ID ?? ""}>
            <GoogleLogin
              onSuccess={(r) => r.credential && onCredential(r.credential)}
              onError={() => setError("Google sign-in failed")}
              theme="outline"
              size="large"
              shape="rectangular"
              text="signin_with"
              width="320"
            />
          </GoogleOAuthProvider>
          {error && (
            <Alert tone="danger" className="w-full">
              <p>{error}</p>
            </Alert>
          )}
        </div>
      </div>
      <p className="text-center text-caption text-ink-3">Answers can be wrong. Always check the cited source.</p>
    </main>
  );
}
