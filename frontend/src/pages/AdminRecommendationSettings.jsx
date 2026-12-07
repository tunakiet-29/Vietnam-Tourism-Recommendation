import { useEffect, useState } from "react";
import {
  CheckCircle2,
  Loader2,
  Save,
  SlidersHorizontal,
} from "lucide-react";

import AdminNavigation from "../components/AdminNavigation";
import ApiErrorState from "../components/ApiErrorState";
import {
  getAdminRecommendationMethod,
  updateAdminRecommendationMethod,
} from "../services/api";

const METHODS = [
  {
    value: "euclidean",
    title: "Euclidean Nearest Patterns",
    description:
      "Find the closest frequent patterns using the existing Euclidean-vector method.",
  },
  {
    value: "fallback",
    title: "Full-history Matching with Fallback",
    description:
      "Match the complete travel history first. If it has no recommendations, try all shorter combinations and rank destinations using weighted support.",
  },
  {
    value: "ml",
    title: "Machine Learning — XGB Ranker",
    description:
      "Rank unvisited destinations using satisfaction ratings, customer segment, and tour type. The model artifact must be trained and installed in the backend.",
  },
];

function AdminRecommendationSettings() {
  const [activeMethod, setActiveMethod] = useState("");
  const [selectedMethod, setSelectedMethod] = useState("");
  const [mlAvailable, setMlAvailable] = useState(false);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");

  useEffect(() => {
    let active = true;

    getAdminRecommendationMethod()
      .then((data) => {
        if (active) {
          setActiveMethod(data.method);
          setSelectedMethod(data.method);
          setMlAvailable(data.ml_available);
        }
      })
      .catch((err) => {
        if (active) {
          setError(
            err.message ||
              "Unable to load recommendation settings."
          );
        }
      })
      .finally(() => {
        if (active) {
          setLoading(false);
        }
      });

    return () => {
      active = false;
    };
  }, []);

  async function handleSave() {
    setSaving(true);
    setError("");
    setSuccess("");

    try {
      const data = await updateAdminRecommendationMethod(
        selectedMethod
      );
      setActiveMethod(data.method);
      setSelectedMethod(data.method);
      setMlAvailable(data.ml_available);
      setSuccess("Recommendation method updated for all users.");
    } catch (err) {
      setError(
        err.message ||
          "Unable to update recommendation settings."
      );
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="min-h-screen bg-[#faf9f7]">
      <AdminNavigation />

      <main className="mx-auto max-w-7xl px-5 py-10 sm:px-8 lg:px-10">
        <div className="mb-8">
          <p className="text-sm font-semibold uppercase tracking-[0.16em] text-[#df6951]">
            Recommendation Settings
          </p>
          <h1 className="mt-2 text-3xl font-bold text-zinc-900">
            Choose the active method
          </h1>
          <p className="mt-3 max-w-2xl text-sm leading-6 text-zinc-600">
            This setting applies globally to recommendations for
            every user and is saved across application restarts.
          </p>
        </div>

        {error && (
          <div className="mb-6">
            <ApiErrorState
              message={error}
              onRetry={() => window.location.reload()}
            />
          </div>
        )}

        {success && (
          <div
            className="mb-6 flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm font-medium text-emerald-800"
            role="status"
          >
            <CheckCircle2 size={18} />
            {success}
          </div>
        )}

        <section className="rounded-2xl border border-zinc-200 bg-white p-6 shadow-sm sm:p-8">
          <div className="mb-6 flex items-center gap-3">
            <span className="flex h-11 w-11 items-center justify-center rounded-xl bg-[#df6951]/10 text-[#df6951]">
              <SlidersHorizontal size={21} />
            </span>
            <div>
              <h2 className="font-semibold text-zinc-900">
                Available algorithms
              </h2>
              <p className="text-sm text-zinc-500">
                Select one method to use across the whole system.
              </p>
            </div>
          </div>

          {loading ? (
            <div className="flex items-center gap-2 py-8 text-sm text-zinc-500">
              <Loader2 className="animate-spin" size={18} />
              Loading settings...
            </div>
          ) : (
            <fieldset
              disabled={saving}
              className="space-y-3"
            >
              <legend className="sr-only">
                Recommendation method
              </legend>
              {METHODS.map((method) => {
                const isSelected =
                  selectedMethod === method.value;
                const unavailable =
                  method.value === "ml" && !mlAvailable;

                return (
                  <label
                    key={method.value}
                    className={`flex gap-4 rounded-xl border p-4 transition ${
                      unavailable
                        ? "cursor-not-allowed opacity-60"
                        : "cursor-pointer"
                    } ${
                      isSelected
                        ? "border-[#df6951] bg-[#df6951]/5"
                        : "border-zinc-200 hover:border-zinc-300"
                    }`}
                  >
                    <input
                      type="radio"
                      name="recommendation-method"
                      value={method.value}
                      checked={isSelected}
                      disabled={unavailable}
                      onChange={() => {
                        setSelectedMethod(method.value);
                        setSuccess("");
                      }}
                      className="mt-1 accent-[#df6951]"
                    />
                    <span className="min-w-0">
                      <span className="flex flex-wrap items-center gap-2 font-semibold text-zinc-900">
                        {method.title}
                        {activeMethod === method.value && (
                          <span className="rounded-full bg-emerald-100 px-2.5 py-1 text-xs font-semibold text-emerald-700">
                            Active
                          </span>
                        )}
                      </span>
                      <span className="mt-1 block text-sm leading-6 text-zinc-600">
                        {method.description}
                      </span>
                      {unavailable && (
                        <span className="mt-2 block text-xs font-medium text-amber-700">
                          Model artifact not found. Train it with
                          {" "}backend/scripts/train_ml_destination_model.py.
                        </span>
                      )}
                    </span>
                  </label>
                );
              })}
            </fieldset>
          )}

          <div className="mt-6 flex justify-end border-t border-zinc-100 pt-5">
            <button
              type="button"
              onClick={handleSave}
              disabled={
                loading ||
                saving ||
                !selectedMethod ||
                selectedMethod === activeMethod
              }
              className="inline-flex cursor-pointer items-center gap-2 rounded-xl bg-[#df6951] px-5 py-3 text-sm font-semibold text-white transition hover:bg-[#cc5a44] disabled:cursor-not-allowed disabled:opacity-50"
            >
              {saving ? (
                <Loader2 className="animate-spin" size={17} />
              ) : (
                <Save size={17} />
              )}
              {saving ? "Saving..." : "Save method"}
            </button>
          </div>
        </section>
      </main>
    </div>
  );
}

export default AdminRecommendationSettings;
