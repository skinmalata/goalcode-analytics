"use client";

import { useState } from "react";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import { supabase, supabaseConfigured } from "@/lib/supabase";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, Label } from "@/components/ui/input";
import { useAuth } from "@/components/providers";

const loginSchema = z.object({ email: z.string().email(), password: z.string().min(6) });
type LoginForm = z.infer<typeof loginSchema>;

export default function LoginPage() {
  const [message, setMessage] = useState<string | null>(null);
  const { user } = useAuth();
  const form = useForm<LoginForm>({ resolver: zodResolver(loginSchema), defaultValues: { email: "", password: "" } });
  const onSubmit = form.handleSubmit(async ({ email, password }) => {
    if (!supabase) return;
    const { error } = await supabase.auth.signInWithPassword({ email, password });
    setMessage(error ? error.message : "Signed in.");
  });
  return (
    <div className="mx-auto max-w-md space-y-4">
      <h1 className="text-3xl font-bold">Sign in</h1>
      <Card>
        <CardHeader><CardTitle>Account access</CardTitle></CardHeader>
        <CardContent>
          {!supabaseConfigured ? (
            <p className="text-sm text-ink-300">Supabase authentication is not configured in this environment. Set NEXT_PUBLIC_SUPABASE_URL and NEXT_PUBLIC_SUPABASE_ANON_KEY.</p>
          ) : user ? (
            <p className="text-sm text-ink-300">Signed in as {user.email}.</p>
          ) : (
            <form className="space-y-4" onSubmit={onSubmit}>
              <div className="space-y-1"><Label htmlFor="email">Email</Label><Input id="email" type="email" {...form.register("email")} /></div>
              <div className="space-y-1"><Label htmlFor="password">Password</Label><Input id="password" type="password" {...form.register("password")} /></div>
              <Button type="submit" className="w-full" disabled={form.formState.isSubmitting}>Sign in</Button>
              {message && <p className="text-sm text-amber-300">{message}</p>}
            </form>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
