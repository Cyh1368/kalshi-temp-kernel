"""Reusable expanding-window models for next-day temperature uncertainty.

Inputs are numeric residuals ``observed_high - forecast_high`` in degrees F.
Rows must be in chronological station-day order, with dates identifying the
target station dates. Feature preprocessing and LASSO selection are performed
inside each fit, so validation observations cannot influence encoders/scaling.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import cached_property
from itertools import product
import numpy as np


def expanding_date_splits(dates, n_splits=4, min_train_days=None,
                          validation_days=None):
    """Yield ``(train_indices, validation_indices)`` expanding chronological folds.

    Each unique date is kept wholly in one side of a fold. By default, all
    dates are divided into ``n_splits + 1`` contiguous blocks; the first block
    is the initial training period and subsequent blocks validate in order.
    Explicit ``min_train_days`` and ``validation_days`` instead create
    successive fixed-width validation blocks after the minimum history.
    """
    d = np.asarray(dates)
    unique = np.unique(d)
    unique.sort()
    if len(unique) < 2:
        raise ValueError("At least two distinct dates are required")
    if validation_days is None:
        if n_splits < 1:
            raise ValueError("n_splits must be positive")
        blocks = [b for b in np.array_split(unique, n_splits + 1) if len(b)]
        if len(blocks) < 2:
            raise ValueError("Not enough dates for requested folds")
        cut = len(blocks[0])
        for block in blocks[1:]:
            val = np.isin(d, block)
            train = np.isin(d, unique[:cut])
            yield np.flatnonzero(train), np.flatnonzero(val)
            cut += len(block)
    else:
        if validation_days < 1:
            raise ValueError("validation_days must be positive")
        start = min_train_days if min_train_days is not None else max(1, len(unique) // 2)
        if start < 1 or start >= len(unique):
            raise ValueError("min_train_days must leave at least one validation date")
        while start < len(unique):
            stop = min(start + validation_days, len(unique))
            yield (np.flatnonzero(np.isin(d, unique[:start])),
                   np.flatnonzero(np.isin(d, unique[start:stop])))
            start = stop


def _matrix(X):
    a = np.asarray(X, dtype=float)
    if a.ndim == 1:
        a = a[:, None]
    if a.ndim != 2:
        raise ValueError("Predictors must be a 2-D numeric matrix")
    return a


def _impute_scale_fit(X):
    # Median imputation and standardization, learned from the training fold.
    med = np.asarray([np.median(col[np.isfinite(col)]) if np.isfinite(col).any() else 0.0
                      for col in X.T])
    z = np.where(np.isfinite(X), X, med)
    mean = z.mean(axis=0)
    scale = z.std(axis=0)
    scale = np.where(scale > 1e-12, scale, 1.0)
    return med, mean, scale, (z - mean) / scale


def _transform(X, med, mean, scale):
    z = np.where(np.isfinite(X), X, med)
    return (z - mean) / scale


def lasso_feature_mask(X, y, alpha=0.01, seasonal_pairs=()):
    """Select columns with training-only LASSO; retain paired seasonal terms.

    ``seasonal_pairs`` contains pairs of column indices, e.g. sine/cosine
    day-of-year columns. If either member survives, both are retained.
    """
    med, mean, scale, z = _impute_scale_fit(_matrix(X))
    target = np.asarray(y, dtype=float)
    target = target - target.mean()
    # Deterministic cyclic coordinate descent for the standard LASSO
    # objective ||y-Xb||²/(2n) + alpha*||b||_1.
    coef = np.zeros(z.shape[1], dtype=float)
    residual = target.copy()
    norms = np.sum(z * z, axis=0) / max(len(z), 1)
    for _ in range(20000):
        largest = 0.0
        for j in range(z.shape[1]):
            if norms[j] <= 1e-15:
                continue
            residual += z[:, j] * coef[j]
            rho = np.dot(z[:, j], residual) / len(z)
            updated = np.sign(rho) * max(abs(rho) - float(alpha), 0.0) / norms[j]
            residual -= z[:, j] * updated
            largest = max(largest, abs(updated - coef[j]))
            coef[j] = updated
        if largest < 1e-9:
            break
    mask = np.abs(coef) > 1e-10
    for i, j in seasonal_pairs:
        if mask[i] or mask[j]:
            mask[i] = mask[j] = True
    return mask, {"median": med, "mean": mean, "scale": scale,
                  "coefficients": coef.copy()}


@dataclass
class ResidualDistribution:
    """Gaussian baseline or Gaussian-kernel residual mixture."""
    kind: str
    residuals: np.ndarray
    weights: np.ndarray
    mean: float = 0.0
    sigma: float = 1.0
    bandwidth: float = 1.0
    effective_neighbors: float | None = None

    @cached_property
    def support(self):
        centers, group = np.unique(self.residuals, return_inverse=True)
        return centers, np.bincount(group, weights=self.weights)

    def cdf(self, x):
        """CDF of residual distribution at scalar or array ``x``."""
        from scipy.special import ndtr
        x = np.asarray(x, dtype=float)
        if self.kind == "gaussian":
            return ndtr((x - self.mean) / self.sigma)
        centers, weights = self.support
        z = (x[..., None] - centers) / self.bandwidth
        return np.sum(ndtr(z) * weights, axis=-1)

    def integer_probabilities(self, forecast_high, lower, upper):
        """Probability for bins with integer labels ``[lower, upper]``.

        The reported high is the nearest integer to a continuous temperature.
        Thus integer k receives mass on [k-.5, k+.5); use ``None`` for an
        open-tail endpoint. Bounds are integer labels and may also be arrays.
        """
        f = np.asarray(forecast_high, dtype=float)
        lo = -np.inf if lower is None else np.asarray(lower, dtype=float) - 0.5
        hi = np.inf if upper is None else np.asarray(upper, dtype=float) + 0.5
        return self.cdf(hi - f) - self.cdf(lo - f)


def fit_gaussian(residuals, sigma_floor=0.25):
    r = np.asarray(residuals, dtype=float)
    r = r[np.isfinite(r)]
    if len(r) == 0:
        raise ValueError("No finite residuals to fit")
    return ResidualDistribution("gaussian", r, np.full(len(r), 1 / len(r)),
                                float(r.mean()), max(float(r.std(ddof=0)), sigma_floor))


def fit_pooled_kde(residuals, bandwidth):
    r = np.asarray(residuals, dtype=float)
    r = r[np.isfinite(r)]
    if len(r) == 0 or bandwidth <= 0:
        raise ValueError("KDE needs finite residuals and positive bandwidth")
    w = np.full(len(r), 1 / len(r))
    return ResidualDistribution("kde", r, w, bandwidth=float(bandwidth),
                                effective_neighbors=float(len(r)))


def fit_conditional_kde(X_train, residuals, x_eval, predictor_bandwidth,
                        error_bandwidth, lasso_alpha=0.01, seasonal_pairs=()):
    """Fit one conditional KDE and return a distribution per evaluation row."""
    X, Xe = _matrix(X_train), _matrix(x_eval)
    y = np.asarray(residuals, dtype=float)
    good = np.isfinite(y)
    X, y = X[good], y[good]
    if predictor_bandwidth <= 0 or error_bandwidth <= 0:
        raise ValueError("Both bandwidths must be positive")
    mask, enc = lasso_feature_mask(X, y, lasso_alpha, seasonal_pairs)
    if not mask.any():
        # Spec-defined equal-weight KDE when LASSO retains no features.
        return [fit_pooled_kde(y, error_bandwidth) for _ in range(len(Xe))], mask
    z = _transform(X, enc["median"], enc["mean"], enc["scale"])[:, mask]
    ze = _transform(Xe, enc["median"], enc["mean"], enc["scale"])[:, mask]
    out = []
    for row in ze:
        d2 = np.sum((z - row) ** 2, axis=1)
        logw = -d2 / (2 * predictor_bandwidth ** 2)
        logw -= np.max(logw)
        w = np.exp(logw)
        w /= w.sum()
        out.append(ResidualDistribution("kde", y, w,
                    bandwidth=float(error_bandwidth),
                    effective_neighbors=float(1 / np.sum(w ** 2))))
    return out, mask


def fit_models(X_train, residuals, X_eval, settings, sigma_floor=0.25,
               seasonal_pairs=()):
    """Fit all three models from selected settings; return eval-row distributions."""
    y = np.asarray(residuals, dtype=float)
    Xe = _matrix(X_eval)
    out = {"gaussian": [fit_gaussian(y, sigma_floor) for _ in range(len(Xe))],
           "pooled_kde": [fit_pooled_kde(y, settings["pooled_kde"]["error_bandwidth"])
                          for _ in range(len(Xe))]}
    conditional, mask = fit_conditional_kde(
        X_train, y, Xe,
        settings["conditional_kde"]["predictor_bandwidth"],
        settings["conditional_kde"]["error_bandwidth"],
        settings["conditional_kde"]["lasso_alpha"], seasonal_pairs)
    out["conditional_kde"] = conditional
    return out, {"selected_feature_indices": np.flatnonzero(mask).tolist(),
                 "effective_neighbors": [d.effective_neighbors for d in conditional]}


def bin_probability_matrix(distributions, forecast_high, bin_lower, bin_upper):
    """Convert per-row residual distributions to probabilities for event bins.

    `bin_lower` and `bin_upper` are same-shaped event-by-bin integer bounds;
    use ``None`` for open tails. Returns one row per event and bin.
    """
    f = np.asarray(forecast_high, dtype=float)
    lower, upper = list(bin_lower), list(bin_upper)
    if len(distributions) != len(f) or len(lower) != len(upper):
        raise ValueError("Event and bin inputs do not align")
    result = np.empty((len(f), len(lower)), dtype=float)
    for i, dist in enumerate(distributions):
        for j, (lo, hi) in enumerate(zip(lower, upper)):
            result[i, j] = dist.integer_probabilities(f[i], lo, hi)
    return result


def ranked_probability_score(probabilities, observed, thresholds=None):
    """Threshold-based RPS (sum, not mean, over integer cut points).

    ``probabilities`` is rows x ordered categories; ``observed`` contains
    category indices. Thresholds are accepted for a documented common grid,
    but category probabilities themselves define the cumulative grid.
    """
    p = np.asarray(probabilities, dtype=float)
    y = np.asarray(observed, dtype=int)
    if p.ndim != 2 or len(y) != len(p):
        raise ValueError("Expected an n-by-category probability matrix")
    cdf = np.cumsum(p, axis=1)[:, :-1]
    target = (y[:, None] <= np.arange(p.shape[1] - 1)[None, :]).astype(float)
    return np.sum((cdf - target) ** 2, axis=1)


def multiclass_scores(probabilities, observed, log_floor=1e-12):
    """Per-event multiclass log loss and summed multiclass Brier score."""
    p = np.asarray(probabilities, dtype=float)
    y = np.asarray(observed, dtype=int)
    if p.ndim != 2 or len(y) != len(p):
        raise ValueError("Expected an n-by-category probability matrix")
    clipped = np.maximum(p[np.arange(len(y)), y], log_floor)
    onehot = np.eye(p.shape[1])[y]
    return -np.log(clipped), np.sum((p - onehot) ** 2, axis=1)


def calibration_bins(probability, observed, n_bins=10):
    """Return equal-width reliability-bin counts, mean forecasts and outcomes."""
    p, y = np.asarray(probability, float), np.asarray(observed, float)
    edges = np.linspace(0, 1, n_bins + 1)
    idx = np.minimum(np.digitize(p, edges[1:-1]), n_bins - 1)
    return [{"bin": i, "count": int((idx == i).sum()),
             "mean_probability": float(p[idx == i].mean()) if np.any(idx == i) else np.nan,
             "observed_rate": float(y[idx == i].mean()) if np.any(idx == i) else np.nan}
            for i in range(n_bins)]


def date_block_bootstrap(dates, score_a, score_b, block_length=7,
                         n_boot=2000, seed=20261128):
    """Paired moving-block bootstrap CI for mean ``score_a-score_b``.

    Rows are dates (potentially station-days); resampling date blocks keeps
    all rows from each sampled date together. Returns point estimate and a
    percentile 95% interval.
    """
    dates, a, b = np.asarray(dates), np.asarray(score_a, float), np.asarray(score_b, float)
    if not (len(dates) == len(a) == len(b)) or len(a) == 0:
        raise ValueError("Bootstrap arrays must have equal nonzero length")
    calendar_dates = dates.astype("datetime64[D]")
    start = calendar_dates.min()
    index = (calendar_dates - start).astype(int)
    length = int(index.max()) + 1
    day_count = np.bincount(index, minlength=length)
    day_sum = np.bincount(index, weights=a - b, minlength=length)
    rng = np.random.default_rng(seed)
    values = []
    offsets = np.arange(block_length)
    for k in range(n_boot):
        starts = rng.integers(length, size=int(np.ceil(length / block_length)))
        picked = ((starts[:, None] + offsets) % length).ravel()[:length]
        count = day_count[picked].sum()
        if count:
            values.append(day_sum[picked].sum() / count)
    return {"difference": float(np.mean(a - b)),
            "ci_2_5": float(np.quantile(values, .025)),
            "ci_97_5": float(np.quantile(values, .975)),
            "block_length_days": int(block_length), "n_boot": int(n_boot),
            "seed": int(seed)}


def tune_bandwidths(X, residuals, dates, forecast_high, error_bandwidths,
                    predictor_bandwidths=(), lasso_alphas=(0.01,),
                    seasonal_pairs=(), category_labels=None, n_splits=4,
                    sigma_floor=0.25, label_available_at=None, fit_cutoff_at=None):
    """Tune Gaussian and KDE settings by mean validation RPS.

    `category_labels` is an ordered common integer temperature grid. If not
    supplied, it is inferred from all observed highs with a two-degree tail
    margin. Return settings and an auditable fold/candidate score table.
    """
    X, y, f = _matrix(X), np.asarray(residuals, float), np.asarray(forecast_high, float)
    d = np.asarray(dates)
    if not (len(X) == len(y) == len(f) == len(d)):
        raise ValueError("X, residuals, forecasts and dates must align")
    observed_high = f + y
    if category_labels is None:
        category_labels = np.arange(int(np.floor(np.nanmin(observed_high))) - 2,
                                    int(np.ceil(np.nanmax(observed_high))) + 3)
    cats = np.asarray(category_labels, dtype=float)
    folds = list(expanding_date_splits(d, n_splits=n_splits))
    available = None if label_available_at is None else np.asarray(label_available_at)
    if available is not None and len(available) != len(d):
        raise ValueError("label_available_at must align with dates")
    cutoffs = None if fit_cutoff_at is None else np.asarray(fit_cutoff_at)
    if cutoffs is not None and len(cutoffs) != len(d):
        raise ValueError("fit_cutoff_at must align with dates")
    from scipy.special import ndtr

    errors = tuple(map(float, error_bandwidths))
    predictors = tuple(map(float, predictor_bandwidths))
    alphas = tuple(map(float, lasso_alphas))
    conditionals = list(product(predictors, alphas))
    all_records = {}
    for fold_no, (tr, va) in enumerate(folds):
        if available is not None:
            cutoff = sorted((cutoffs if cutoffs is not None else d)[va].tolist())[0]
            tr = tr[available[tr] <= cutoff]
        if not len(tr):
            raise ValueError("No training labels were available before validation")
        thresholds = cats[None, :] + 0.5 - f[va, None]
        truth = observed_high[va, None] <= cats[None, :]
        base = {
            "fold": fold_no, "train_n": len(tr), "validation_n": len(va),
            "train_start": str(sorted(d[tr].tolist())[0]),
            "train_end": str(sorted(d[tr].tolist())[-1]),
            "validation_start": str(sorted(d[va].tolist())[0]),
            "validation_end": str(sorted(d[va].tolist())[-1]),
        }

        def record(key, score, features=(), neighbors=None):
            model, h, q, alpha = key
            all_records.setdefault(key, []).append({
                **base, "model": model, "error_bandwidth": h,
                "predictor_bandwidth": q, "lasso_alpha": alpha,
                "rps": float(score), "selected_feature_indices": list(features),
                "mean_effective_neighbors": neighbors,
            })

        gaussian = fit_gaussian(y[tr], sigma_floor)
        cumulative = gaussian.cdf(thresholds)
        record(("gaussian", None, None, None), np.mean(np.sum((cumulative - truth) ** 2, axis=1)))
        centers, group = np.unique(y[tr], return_inverse=True)
        by_center = [group == j for j in range(len(centers))]
        pooled = np.bincount(group) / len(tr)
        weights = [np.broadcast_to(pooled, (len(va), len(centers)))]
        metadata = [((), None)]
        for q, alpha in conditionals:
            dist, mask = fit_conditional_kde(X[tr], y[tr], X[va], q, 1.0, alpha, seasonal_pairs)
            day_weights = np.stack([model.weights for model in dist])
            weights.append(np.stack([day_weights[:, mask].sum(axis=1)
                                     for mask in by_center], axis=1))
            metadata.append((np.flatnonzero(mask).tolist(),
                             float(np.mean([model.effective_neighbors for model in dist]))))
        # Duplicate residuals have identical kernels. Keep per-day weights
        # for neighbor diagnostics and sum them by center for CDF evaluation.
        center_weights = np.stack(weights, axis=1)
        for h in errors:
            totals = np.zeros(len(weights))
            for start in range(0, len(va), 16):
                stop = start + 16
                edges = thresholds[start:stop, :, None] - centers[None, None, :]
                kernels = ndtr(edges / h)
                cumulative = center_weights[start:stop] @ kernels.transpose(0, 2, 1)
                totals += np.sum((cumulative - truth[start:stop, None, :]) ** 2, axis=(0, 2))
            keys = [("pooled_kde", h, None, None)]
            keys += [("conditional_kde", h, q, alpha) for q, alpha in conditionals]
            for key, score, (features, neighbors) in zip(keys, totals / len(va), metadata):
                record(key, score, features, neighbors)

    records = []
    best = {}
    for key, items in all_records.items():
        mean_rps = float(np.average([row["rps"] for row in items],
                                    weights=[row["validation_n"] for row in items]))
        for row in items:
            row["candidate_mean_rps"] = mean_rps
        records.extend(items)
        name, h, q, alpha = key
        if name not in best or mean_rps < best[name]["mean_rps"]:
            best[name] = {"model": name, "error_bandwidth": h, "predictor_bandwidth": q,
                          "lasso_alpha": alpha, "mean_rps": mean_rps}
    return {"best": best, "fold_scores": records, "category_labels": cats.tolist(),
            "sigma_floor": float(sigma_floor)}
