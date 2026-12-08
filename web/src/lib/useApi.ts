import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, AuthError } from "./api";

interface State<T> {
  data: T | null;
  error: string | null;
  loading: boolean;
}

// Fetches a dashboard endpoint and sends the visitor to /login when the session is gone.
export function useApi<T>(path: string | null) {
  const navigate = useNavigate();
  const [state, setState] = useState<State<T>>({ data: null, error: null, loading: Boolean(path) });

  const load = useCallback(async () => {
    if (!path) return;
    setState((prev) => ({ ...prev, loading: true }));
    try {
      const data = await api<T>(path);
      setState({ data, error: null, loading: false });
    } catch (error) {
      if (error instanceof AuthError) {
        navigate("/login", { replace: true });
        return;
      }
      setState((prev) => ({ ...prev, error: (error as Error).message, loading: false }));
    }
  }, [path, navigate]);

  useEffect(() => {
    load();
  }, [load]);

  return { ...state, reload: load };
}
