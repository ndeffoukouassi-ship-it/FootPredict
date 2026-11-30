"use client";

import { useQuery } from "@tanstack/react-query";
import { useParams } from "next/navigation";
import Link from "next/link";
import axios from "axios";
import { getMatchAnalysis, getPrediction } from "@/lib/api";
import PredictionCard from "@/components/match/PredictionCard";

export default function MatchPage() {
  const params = useParams();
  const id = Number(params.id);

  const { data: analysis, isLoading: loadingAnalysis } = useQuery({
    queryKey: ["analysis", id],
    queryFn: () => getMatchAnalysis(id),
    enabled: !!id,
  });

  const { data: prediction, isLoading: loadingPrediction, error: predictionError } = useQuery({
    queryKey: ["prediction", id],
    queryFn: () => getPrediction(id),
    enabled: !!id,
    retry: false,
  });

  if (loadingAnalysis) {
    return (
      <div className="space-y-6">
        <div className="h-12 w-64 bg-slate-700 rounded animate-pulse" />
        <div className="h-64 w-full rounded-xl bg-slate-700 animate-pulse" />
      </div>
    );
  }

  if (!analysis) {
    return <div className="space-y-4"><div className="text-red-400">Match introuvable ou erreur API</div><Link href="/" className="inline-flex rounded-xl bg-emerald-600 px-5 py-3 font-semibold text-white">← Retour aux matchs</Link></div>;
  }

  const { fixture } = analysis;
  const sparseHistory = axios.isAxiosError(predictionError) && predictionError.response?.status === 422;

  return (
    <div className="space-y-8 max-w-4xl">
      <Link href="/" className="inline-flex min-h-12 items-center rounded-xl bg-emerald-600 px-5 py-3 font-semibold text-white hover:bg-emerald-500">← Retour aux matchs</Link>
      {/* Header match */}
      <div className="bg-slate-700 border border-slate-500 rounded-2xl p-6">
        <div className="text-sm text-slate-300 mb-2">
          {fixture.league_name} • {fixture.league_country}
        </div>
        <div className="flex items-center justify-center gap-8 text-2xl font-bold">
          <span className="text-right flex-1">{fixture.home_team.name}</span>
          <span className="text-slate-300 text-lg">vs</span>
          <span className="flex-1">{fixture.away_team.name}</span>
        </div>
        {fixture.home_goals != null && fixture.away_goals != null && (
          <p className="mt-3 text-center text-lg font-semibold">Score : {fixture.home_goals} - {fixture.away_goals}</p>
        )}
      </div>


      <h2 className="text-2xl font-bold text-white">🎯 Pronostic du match</h2>
      {/* Afficher uniquement des pronostics fondés sur des données suffisantes */}
      {prediction ? (
        <div className="space-y-3">
          <p className="text-sm text-amber-200">
            Estimation expérimentale basée sur de vrais résultats passés, pas une certitude ni une promesse de gain.
          </p>
          <PredictionCard prediction={prediction} />
          {prediction.analysis.history_source === "API-FOOTBALL" ? (
            <p className="text-xs text-slate-300">
              Données : API-FOOTBALL Pro. Les probabilités sont estimées et ne garantissent pas de résultat.
            </p>
          ) : (
            <p className="text-xs text-slate-300">
              Données : <a className="underline" href="https://github.com/oladeeayo/open-matchday" target="_blank" rel="noopener noreferrer">open-matchday</a>
              {" "}— réutilisation non commerciale, droits des fournisseurs d&apos;origine réservés.
            </p>
          )}
        </div>
      ) : loadingPrediction ? (
        <p className="rounded-xl bg-slate-700 p-5 text-slate-200">Vérification des statistiques disponibles…</p>
      ) : (
        <div role="status" className="rounded-xl border border-amber-500/40 bg-slate-700 p-5">
          <h3 className="font-semibold text-amber-200">Pronostic indisponible</h3>
          <p className="mt-2 text-sm text-slate-200">
            {sparseHistory
              ? "Les historiques disponibles sont insuffisants pour calculer des probabilités crédibles. Aucune estimation inventée ne sera affichée."
              : "Le calcul du pronostic n’est pas disponible actuellement. Consulte la fiche du match et réessaie plus tard."}
          </p>
        </div>
      )}

      <section aria-labelledby="analyse-gratuite-title" className="rounded-2xl border border-emerald-500/40 bg-slate-700 p-5 sm:p-6">
        <div className="mb-5">
          <h2 id="analyse-gratuite-title" className="text-xl font-bold text-white">
            📊 Analyse des deux équipes
          </h2>
          <p className="mt-2 text-sm text-slate-200">
            Comparaison basée sur les derniers résultats et classements réellement disponibles, et non sur des chiffres inventés.
          </p>
        </div>

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          {([
            { team: fixture.home_team, standing: analysis.home_standing, recent: analysis.home_recent, label: "Équipe à domicile" },
            { team: fixture.away_team, standing: analysis.away_standing, recent: analysis.away_recent, label: "Équipe à l’extérieur" },
          ]).map(({ team, standing, recent, label }) => (
            <div key={team.id} className="rounded-xl border border-slate-500 bg-slate-800 p-4">
              <p className="text-xs uppercase tracking-wide text-emerald-300">{label}</p>
              <h3 className="mt-1 text-lg font-bold text-white">{team.name}</h3>
              {standing ? (
                <div className="mt-3 space-y-1 text-sm text-slate-200">
                  <p><strong className="text-white">{standing.rank}e place</strong> — {standing.points} points en {standing.played} rencontres</p>
                  <p>{standing.won} victoires · {standing.drawn} nuls · {standing.lost} défaites</p>
                  <p>{standing.goals_for} buts marqués · {standing.goals_against} encaissés</p>
                  {standing.form && <p>Forme indiquée au classement : {standing.form}</p>}
                </div>
              ) : (
                <p className="mt-3 text-sm text-slate-300">
                  Classement indisponible pour cette équipe ou cette compétition.
                </p>
              )}
              <div className="mt-4 border-t border-slate-600 pt-3">
                <h4 className="font-semibold text-white">Dernier résultat accessible</h4>
                {recent.length > 0 ? (
                  <div className="mt-2 space-y-2">
                    {recent.map((item, i) => (
                      <div key={i} className="text-sm text-slate-200">
                        <p className="font-semibold text-white">
                          {item.result === "V" ? "Victoire" : item.result === "N" ? "Match nul" : "Défaite"} · {item.goals_for}–{item.goals_against}
                        </p>
                        <p>Contre {item.opponent} ({item.at_home ? "domicile" : "extérieur"})</p>
                        <p className="text-xs text-slate-400">{new Date(item.date).toLocaleDateString("fr-FR", { timeZone: "UTC" })}</p>
                      </div>
                    ))}
                  </div>
                ) : (
                  <p className="mt-2 text-sm text-slate-300">Aucun résultat récent exploitable dans cette source.</p>
                )}
              </div>
            </div>
          ))}
        </div>

        {analysis.analysis_summary.length > 0 && (
          <div className="mt-5 rounded-xl bg-slate-800 p-4">
            <h3 className="font-semibold text-white">Lecture du match</h3>
            <ul className="mt-3 list-disc space-y-2 pl-5 text-sm text-slate-200">
              {analysis.analysis_summary.map((line, index) => <li key={index}>{line}</li>)}
            </ul>
          </div>
        )}
        <p className="mt-4 text-xs text-amber-200">
          Données incomplètes : cette lecture est descriptive et ne permet pas de garantir le résultat ni d’établir un favori fiable.
        </p>
      </section>

      <div className="rounded-xl border border-sky-500/40 bg-slate-700 p-5">
        <p className="font-semibold text-sky-200">Données disponibles : {fixture.provider === "API-FOOTBALL" ? "API-FOOTBALL Pro" : "TheSportsDB et open-matchday (Brésil 2026)"}</p>
        <ul className="mt-3 list-disc space-y-1 pl-5 text-sm text-slate-200">
          {analysis.notes.map((note, i) => <li key={i}>{note}</li>)}
        </ul>
      </div>

      {/* Blessures */}
      {analysis.injuries.length > 0 && (
        <div className="bg-slate-700 border border-slate-500 rounded-xl p-5">
          <h3 className="font-semibold mb-3">Blessures & absences</h3>
          <div className="space-y-2">
            {analysis.injuries.map((inj, i) => (
              <div key={i} className="flex items-center justify-between text-sm">
                <span>{inj.player_name}</span>
                <span className="text-xs bg-slate-600 text-slate-200 px-2 py-0.5 rounded">
                  {inj.importance}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}
      <Link href="/" className="flex min-h-12 w-full items-center justify-center rounded-xl bg-emerald-600 px-5 py-3 font-semibold text-white hover:bg-emerald-500">← Terminer l’analyse et retourner aux matchs</Link>
    </div>
  );
}
