"""Eval report metric definitions (one deployment, one run). Every figure below says what it counts and what
its denominator is; the report shows those counts next to every percentage.

Units. A *case* is one eval-set row run on one deployment (one result). A *question answer* is
one (case, question) pair. A case can carry several questions; a case with no label for a
question does not take part in that question's figures.

Case outcomes. ``answered``: the call succeeded and returned answers. ``abstained``: the call
succeeded but took the fallback path or returned nothing. ``error``: the call failed.
n_cases = n_answered + n_abstained + n_errored.

Case correctness. A case is *correct* when it has at least one labelled question and every
labelled question is answered correctly. Abstained and errored cases are never correct. They
stay in every denominator (a deployment that does not answer has not got the case right) and
are also counted on their own.

Headline ``accuracy`` = sum(weight of correct cases) / sum(weight of all cases), a CASE-level
figure weighted by each case's ``weight``. ``accuracy_unweighted`` = n_correct / n_cases.
``answered_accuracy`` = correct answered cases / n_answered (None when nothing was answered).
``abstain_rate`` = n_abstained / n_cases; ``error_rate`` = n_errored / n_cases.

Per-question ``accuracy`` = correct question answers / ``n`` where ``n`` is the number of cases
labelled for that question, unweighted, errored and abstained cases included as wrong. This is
a QUESTION-level figure and is expected to be higher than the case-level headline whenever a
case carries more than one question. ``n_answered`` of those ``n`` came from answered cases.

Confusion matrix (select and judge questions): rows are the expected label, columns the
predicted label; a case that was not answered is predicted ``NONE_LABEL``. Judge labels are
``true``/``false``. Cell counts are cases (unweighted) and sum to ``n``.

Precision/recall/F1 per label come from that matrix. ``NONE_LABEL`` is not a label of its own:
an unanswered case is a false negative for its expected label and is no label's false
positive. Macro F1 of a question = mean F1 over labels with support > 0 (labels only ever
predicted are excluded). Headline ``macro_f1`` = mean of the per-question macro F1 values over
questions that have one.

``mae`` (score questions with numeric labels): mean absolute error over the ``n_scored``
question answers that were answered with a number. Unanswered cases do not enter MAE.

Calibration: one point per answered question answer that carries a confidence, as
(confidence, correct). ``n_points`` counts those answers and ``n_cases`` the distinct cases
they come from, so a 12-case run with two questions can show up to 24 points. Bin accuracy is
correct points / points in the bin. Unanswered cases contribute no points.

Abstention (undecided answers). A question answer is an *abstention* when the call answered but the
answer is undecided: answer kind ``undecided``, an explicit ``undecided``/``abstain`` value, or a
judge probability inside the undecided band around 0.5 (the policy question definition has no
threshold of its own, so the band is exactly p == 0.5, the same rule the answer presenter uses; 0.3
is a "no" and 0.7 a "yes"). An abstention is never correct, has no predicted label and carries no
confidence. In the confusion matrix it is its own column (``ABSTAIN_LABEL``), a false negative for
its expected label and no label's false positive. Per question: ``n_undecided``; ``n_decided`` =
answered cases minus undecided; ``answered_accuracy`` = correct / n_decided; ``answered_rate`` =
n_decided / n; ``undecided_rate`` = n_undecided / n. ``accuracy`` keeps n in the denominator.
Abstentions are excluded from calibration (``n_undecided_excluded`` says how many). Runs stored
before this rule carry no abstention flag and keep their original figures.

Latency percentiles use the cases that report a latency; cost_per_correct = total cost /
n_correct (None when no case is correct).

The implementations are in ``huf.ai.decision.evaluation.metrics``; the tests with hand-computed values
are in ``huf.ai.decision.tests.test_eval_report_numbers_pure``.
"""
