"""Bradley-Terry MLE ELO, adapted from orq-battlebench/ranking.py.

Pure Python, no numpy/scipy. Ties split 0.5 / 0.5 (standard Bradley-Terry
treatment); percentile bootstrap CIs; optional length-controlled fit.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass


def build_wins_matrix(
    matches: list[tuple[str, str, str]],
) -> dict[str, dict[str, float]]:
    """Given (winner, loser, outcome) triples, build wins[i][j] = matches i beat j.

    ``outcome`` is 'winner' (winner beat loser) or 'tie'. For ties the inputs are
    the two participants and each gets 0.5.
    """
    wins: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for a, b, outcome in matches:
        if outcome == "tie":
            wins[a][b] += 0.5
            wins[b][a] += 0.5
        else:  # 'winner', a beat b
            wins[a][b] += 1.0
    return wins


# Virtual ties per model against a fixed 1000-rated anchor. A model that loses
# (or wins) every round has no finite MLE: its strength ran to the 1e-10 floor
# and printed as exactly -3000 on a 5-model, 2-round run. One tie is a weak
# prior: it caps a sweep without visibly moving models that have a real record.
PRIOR_TIES = 1.0


def bradley_terry_mle(
    wins: dict[str, dict[str, float]],
    models: list[str],
    iterations: int = 1000,
    tol: float = 1e-6,
) -> dict[str, float]:
    """Iterative MAP fit (MLE plus ``PRIOR_TIES`` virtual ties against a fixed
    anchor). Returns {model: elo} anchored so geometric mean = 1000."""
    if not models:
        return {}
    # Flat lists, not dicts: the bootstrap runs this fit 1000 times per report.
    # The anchor sits at strength 1, so its ties add 0.5 * PRIOR_TIES wins and
    # PRIOR_TIES games at 1 / (r_i + 1).
    won: list[float] = []
    met: list[list[tuple[int, float]]] = []  # per model: (opponent, games against it)
    for i in models:
        beat = wins.get(i, {})
        won.append(0.5 * PRIOR_TIES + sum(beat.get(j, 0) for j in models if j != i))
        games = [
            (k, beat.get(j, 0) + wins.get(j, {}).get(i, 0)) for k, j in enumerate(models) if j != i
        ]
        met.append([(k, n) for k, n in games if n > 0])

    strength = [1.0] * len(models)
    for _ in range(iterations):
        settled = True
        for m, old in enumerate(strength):
            denominator = PRIOR_TIES / (old + 1.0)
            for k, n in met[m]:
                denominator += n / (old + strength[k])
            strength[m] = new = won[m] / denominator
            if abs(new - old) >= tol:
                settled = False

        # No per-iteration rescale: the anchor pins the scale, and rescaling
        # would move the models relative to it. Anchor once, after the fit.
        if settled:
            break

    ratings = dict(zip(models, strength, strict=True))
    log_mean = sum(math.log(r) for r in ratings.values()) / len(ratings)
    return {m: 400 * (math.log(r) - log_mean) / math.log(10) + 1000 for m, r in ratings.items()}


@dataclass(frozen=True)
class StyleFit:
    """A length-controlled fit that either converged or says so.

    The previous version returned wherever 2000 fixed gradient steps stopped.
    On the committed example run that was gamma=3.44 against a true MLE of
    18.3, and the column fit at the wrong gamma reordered the leaderboard
    (RES-1150). A fit that cannot certify convergence reports it, and the
    caller publishes no coefficient rather than a number that measures the
    iteration budget.

    ``converged`` is the whole-fit verdict (every played rating and gamma at
    an interior optimum), the bar for publishing the length-adjusted column.
    ``gamma_converged`` judges the length coefficient alone: a bootstrap
    resample can crater one model's rating (all its rounds redrawn as losses)
    while gamma sits at a perfectly good maximum, and calling that draw
    "gamma separated" would misstate which parameter failed.
    """

    elo: dict[str, float]
    gamma: float
    converged: bool
    gamma_converged: bool


def _style_loglik(
    theta: list[float], gamma: float, feats: list[tuple[int, int, float, float]]
) -> float:
    """Bernoulli log-likelihood of the joint fit; ties contribute half each way."""
    s = 0.0
    for a, b, y, d in feats:
        z = max(-30.0, min(30.0, theta[a] - theta[b] + gamma * d))
        p = 1.0 / (1.0 + math.exp(-z))
        s += y * math.log(max(p, 1e-12)) + (1.0 - y) * math.log(max(1.0 - p, 1e-12))
    return s


# Identifiability probe: refit theta with gamma pinned this far from the
# optimum and demand the profile likelihood actually drops. On collinear data
# (a single length ratio makes d a linear function of the pair indicator) the
# likelihood is flat along a theta/gamma ridge, every per-parameter curvature
# looks healthy, and the "optimum" is wherever the path stopped: the exact
# arbitrary-coefficient failure this module exists to refuse. Measured margins
# on the committed run: the drop at +0.5 is ~1e-3; on an exact ridge it is 0
# to float precision, so the tolerance sits orders of magnitude from both.
_PROBE_GAMMA_SHIFT = 0.5
_PROBE_FLAT_TOL = 1e-6


def _profile_loglik_at(
    feats: list[tuple[int, int, float, float]],
    theta0: list[float],
    gamma: float,
    played: set[int],
    gtol: float,
    max_iter: int = 200,
) -> float:
    """Max log-likelihood over theta with gamma pinned, warm-started."""
    theta = list(theta0)
    ll = _style_loglik(theta, gamma, feats)
    for _ in range(max_iter):
        g_theta = [0.0] * len(theta)
        h_theta = [1e-9] * len(theta)
        for a, b, y, d in feats:
            z = max(-30.0, min(30.0, theta[a] - theta[b] + gamma * d))
            p = 1.0 / (1.0 + math.exp(-z))
            w = max(p * (1.0 - p), 1e-9)
            g_theta[a] += y - p
            g_theta[b] -= y - p
            h_theta[a] += w
            h_theta[b] += w
        if max(abs(g) for g in g_theta) < gtol:
            break
        step = 1.0
        while step > 1e-8:
            cand = [t + step * g_theta[i] / h_theta[i] for i, t in enumerate(theta)]
            mean = sum(cand[i] for i in played) / len(played)
            cand = [t - mean for t in cand]
            cand_ll = _style_loglik(cand, gamma, feats)
            if cand_ll > ll:
                break
            step /= 2
        else:
            break
        theta, ll = cand, cand_ll
    return ll


def style_controlled_elo(
    rows: list[tuple[str, str, float, int, int]],
    models: list[str],
    max_iter: int = 500,
    gtol: float = 1e-6,
    warm: StyleFit | None = None,
) -> StyleFit:
    """Bradley-Terry as logistic regression with a length-difference covariate.

    The LMArena style-control / length-controlled AlpacaEval approach:
    P(A wins) = sigmoid(theta_a - theta_b + gamma * d) with
    d = (len_a - len_b) / (len_a + len_b) in characters, fit jointly, then the
    reported rating zeroes the length term. gamma > 0 means the jury favored
    longer answers.

    Diagonal-Newton with a backtracking line search on the log-likelihood,
    stopping on the **gradient norm**. Each piece is load-bearing: plain
    gradient descent needed ~500k iterations to reach this MLE (the shipped
    2000 got a fifth of the way and shipped that), an undamped Newton step
    diverges outright on this likelihood, and a step-size stopping test never
    fires on a slow crawl. On separable data (the longer answer always wins)
    no finite maximum exists; the loop runs out and returns converged=False.

    ``rows``: (model_a, model_b, y, len_a, len_b) with y = 1.0 A wins,
    0.0 B wins, 0.5 tie. ``elo`` is anchored like ``bradley_terry_mle``
    (geometric mean at 1000).
    """
    if not rows or not models:
        return StyleFit({m: 1000.0 for m in models}, 0.0, converged=True, gamma_converged=True)
    idx = {m: i for i, m in enumerate(models)}
    feats = [
        (idx[a], idx[b], y, (la - lb) / (la + lb) if (la + lb) > 0 else 0.0)
        for a, b, y, la, lb in rows
    ]
    ln10 = math.log(10)
    if warm is None:
        theta = [0.0] * len(models)
        gamma = 0.0
    else:
        # Bootstrap draws start at the full-data optimum: a resample's maximum
        # sits nearby, so a converged draw takes a handful of steps instead of
        # hundreds, and a separated one runs off immediately instead of
        # spending its whole budget mid-climb and being miscounted.
        theta = [(warm.elo.get(m, 1000.0) - 1000.0) * ln10 / 400.0 for m in models]
        gamma = warm.gamma
    played = {a for a, _b, _y, _d in feats} | {b for _a, b, _y, _d in feats}
    if warm is not None and played:
        # Re-anchor over the models this data actually plays, up front: a
        # resample can be missing a model, and a fit that accepts zero steps
        # (the warm point is already its optimum) would otherwise return
        # ratings still centered on the ghost. Uniform shift, loglik-invariant.
        mean0 = sum(theta[i] for i in played) / len(played)
        theta = [t - mean0 for t in theta]
    ll = _style_loglik(theta, gamma, feats)
    has_length_signal = any(f[3] != 0.0 for f in feats)
    converged = False
    gamma_converged = False
    for _ in range(max_iter):
        g_theta = [0.0] * len(models)
        g_gamma = 0.0
        h_theta = [1e-9] * len(models)  # Hessian-diagonal floor: unplayed models
        h_gamma = 1e-9
        for a, b, y, d in feats:
            z = max(-30.0, min(30.0, theta[a] - theta[b] + gamma * d))
            p = 1.0 / (1.0 + math.exp(-z))
            w = max(p * (1.0 - p), 1e-9)
            err = y - p
            g_theta[a] += err
            g_theta[b] -= err
            g_gamma += err * d
            h_theta[a] += w
            h_theta[b] += w
            h_gamma += w * d * d
        # A vanishing gradient is necessary, not sufficient: separable data
        # drives every p toward 1, so errors AND curvature both collapse
        # toward gtol, and "the optimum" is wherever saturation stalled, with
        # theta and gamma split arbitrarily. An interior maximum keeps
        # per-parameter curvature orders of magnitude above that (every
        # unsaturated row contributes p(1-p) ~ 0.1). Parameters with no data
        # are exempt: an unplayed model stays anchored at 0, and all-equal
        # lengths legitimately pin gamma there too.
        gamma_converged = abs(g_gamma) < gtol and (not has_length_signal or h_gamma > 100 * gtol)
        if max(max(abs(g) for g in g_theta), abs(g_gamma)) < gtol:
            converged = gamma_converged and all(h_theta[i] > 100 * gtol for i in played)
            break
        step = 1.0
        while step > 1e-8:
            cand_theta = [t + step * g_theta[i] / h_theta[i] for i, t in enumerate(theta)]
            cand_gamma = gamma + step * g_gamma / h_gamma
            # Anchor over played models only, loglik-invariant either way: a
            # warm-started resample can be missing a model entirely, and a
            # mean over its ghost theta would shift every real rating.
            mean = sum(cand_theta[i] for i in played) / len(played)
            cand_theta = [t - mean for t in cand_theta]
            cand_ll = _style_loglik(cand_theta, cand_gamma, feats)
            if cand_ll > ll:
                break
            step /= 2
        else:
            # No ascent step exists at float precision. For gamma this is a
            # verdict, not a failure: the flag above says whether it settled
            # (a draw that craters one model stalls here with gamma at a
            # perfectly good maximum). The whole fit stays unconverged.
            break
        theta, gamma, ll = cand_theta, cand_gamma, cand_ll
    if gamma_converged and has_length_signal:
        # Per-parameter curvature cannot see a flat *direction*: with a single
        # length ratio, d is a linear function of the pair indicator and the
        # likelihood is constant along a theta/gamma ridge, so the "optimum"
        # is path-dependent. Pin gamma off to one side, refit theta, and
        # demand the profile likelihood drop; on a ridge it will not.
        probed = _profile_loglik_at(feats, theta, gamma + _PROBE_GAMMA_SHIFT, played, gtol)
        if ll - probed < _PROBE_FLAT_TOL:
            gamma_converged = False
            converged = False
    for i in range(len(theta)):
        if i not in played:
            theta[i] = 0.0  # a model with no rows keeps the 1000 anchor, warm or not
    elo = {m: 400 * theta[i] / ln10 + 1000 for m, i in idx.items()}
    return StyleFit(elo, gamma, converged, gamma_converged)


@dataclass(frozen=True)
class GammaInterval:
    """Percentile interval for the length coefficient, honest about infinity.

    A resample where the longer answer always wins has no finite MLE; its fit
    never converges. Such draws are placed at signed infinity rather than
    dropped, so they widen the interval instead of silently tightening it. A
    bound that lands on infinity reports as None (unbounded on that side).
    """

    lo: float | None
    hi: float | None
    # Draws whose gamma has no finite identified maximum: true separation, a
    # flat ridge, or a budget that ran out mid-climb. All refuse the same way.
    separated: int
    draws: int

    @property
    def excludes_zero(self) -> bool:
        """[lo, +inf) excludes 0 iff lo > 0; (-inf, hi] iff hi < 0."""
        if self.lo is not None and self.lo > 0.0:
            return True
        return self.hi is not None and self.hi < 0.0


def bootstrap_gamma(
    rows: list[tuple[str, str, float, int, int]],
    models: list[str],
    draws: int = 400,
    seed: int = 42,
    max_iter: int = 1000,
    warm: StyleFit | None = None,
) -> GammaInterval:
    """Bootstrap the length coefficient over the style rows.

    Its own resample: the rating bootstrap's draws carry (a, b, verdict)
    triples with no lengths, so gamma cannot be read off them. Pass the
    full-data fit as ``warm`` so each draw starts at that optimum.
    """
    # ponytail: a draw that hasn't converged by max_iter counts as separated,
    # which can only widen the interval; raise max_iter if that margin matters
    import random

    rng = random.Random(seed)
    vals: list[float] = []
    separated = 0
    for _ in range(draws):
        resampled = [rows[rng.randrange(len(rows))] for _ in rows]
        fit = style_controlled_elo(resampled, models, max_iter=max_iter, warm=warm)
        # gamma_converged, not converged: a draw may crater one model's rating
        # (that parameter separates) while gamma sits at a clean maximum, and
        # this interval is about gamma alone.
        if fit.gamma_converged:
            vals.append(fit.gamma)
        else:
            separated += 1
            # Signed by the direction the draw ran. A draw stalled at exactly
            # 0.0 has no direction of its own; fall back to the full-data
            # fit's, which is always present on the driver path (warm=fit).
            direction = fit.gamma or (warm.gamma if warm is not None else 0.0) or 1.0
            vals.append(math.copysign(math.inf, direction))
    lo, hi = _percentiles(vals)
    return GammaInterval(
        lo=None if math.isinf(lo) else lo,
        hi=None if math.isinf(hi) else hi,
        separated=separated,
        draws=draws,
    )


# Resamples per bootstrap. 1000 costs about a second for 8 models and 140 rounds, and
# steadies the tails; 200 left the 2.5th percentile jumping between runs.
BOOTSTRAP_ITERATIONS = 1000


def bootstrap_draws(
    matches: list[tuple[str, str, str]],
    models: list[str],
    iterations: int = BOOTSTRAP_ITERATIONS,
    seed: int = 42,
) -> list[dict[str, float]]:
    """One refitted rating vector per resample, kept whole.

    Callers summarize these same draws rather than resampling per question, so
    an interval and a difference computed for one report always describe the
    same bootstrap. Resampling twice would agree only for as long as both call
    sites happened to pass the same seed.
    """
    import random

    rng = random.Random(seed)
    out: list[dict[str, float]] = []
    for _ in range(iterations):
        resampled = [matches[rng.randrange(len(matches))] for _ in matches]
        ratings = bradley_terry_mle(build_wins_matrix(resampled), models, iterations=300)
        out.append({m: ratings.get(m, 1000.0) for m in models})
    return out


def _percentiles(vals: list[float]) -> tuple[float, float]:
    """Nearest-rank 2.5/97.5 percentiles on (n-1), symmetric at both tails."""
    vals = sorted(vals)
    n = len(vals)
    return vals[int(0.025 * (n - 1))], vals[int(0.975 * (n - 1))]


def bootstrap_ci(
    matches: list[tuple[str, str, str]],
    models: list[str],
    iterations: int = BOOTSTRAP_ITERATIONS,
    seed: int = 42,
) -> dict[str, tuple[float, float]]:
    """Percentile bootstrap 95% CI on the BT-MLE ratings.

    Resamples the outcome list with replacement ``iterations`` times and
    refits. Small pools + few comparisons => wide intervals, which is the
    honest output.

    These are *marginal* intervals: read one at a time. Two of them overlapping
    says nothing about whether those two models differ, because they are drawn
    from the same resamples and share the anchoring. For that question use
    ``paired_difference``.
    """
    if not matches:
        return {m: (1000.0, 1000.0) for m in models}
    return ci_from_draws(bootstrap_draws(matches, models, iterations, seed), models)


def ci_from_draws(
    draws: list[dict[str, float]], models: list[str]
) -> dict[str, tuple[float, float]]:
    """Marginal 95% intervals from pre-computed draws."""
    if not draws:
        return {m: (1000.0, 1000.0) for m in models}
    return {m: _percentiles([d[m] for d in draws]) for m in models}


@dataclass(frozen=True)
class Difference:
    """The bootstrap distribution of one model's rating minus another's.

    ``lo``/``hi`` are the 95% interval on that difference; it excluding 0 is
    what "separated" means. ``win_rate`` is the share of resamples where the
    first model came out ahead, which stays readable when the interval doesn't
    exclude 0: "ahead in 71% of resamples" is a measurement, where "tied" would
    be a claim the data cannot support.
    """

    lo: float
    hi: float
    win_rate: float

    @property
    def separated(self) -> bool:
        """True when the interval excludes 0, in either direction."""
        return self.lo > 0.0 or self.hi < 0.0


def paired_difference(
    matches: list[tuple[str, str, str]],
    models: list[str],
    a: str,
    b: str,
    iterations: int = BOOTSTRAP_ITERATIONS,
    seed: int = 42,
) -> Difference:
    """Bootstrap ``rating[a] - rating[b]``, differenced within each resample.

    Subtracting two marginal intervals instead would ignore that the two
    ratings move together across resamples, and give an interval far too wide
    to ever separate anything.
    """
    if not matches:
        return Difference(lo=0.0, hi=0.0, win_rate=0.5)
    return difference_from_draws(bootstrap_draws(matches, models, iterations, seed), a, b)


def difference_from_draws(draws: list[dict[str, float]], a: str, b: str) -> Difference:
    """``rating[a] - rating[b]`` from pre-computed draws, differenced per draw."""
    if not draws:
        return Difference(lo=0.0, hi=0.0, win_rate=0.5)
    diffs = [d[a] - d[b] for d in draws]
    lo, hi = _percentiles(diffs)
    return Difference(lo=lo, hi=hi, win_rate=sum(d > 0 for d in diffs) / len(diffs))
