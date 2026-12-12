from dataclasses import dataclass

from app.services.reranking import rerank


@dataclass(frozen=True)
class EvaluationCase:
    name: str
    post_text: str
    profiles: tuple[str, ...]
    relevant_profile_indexes: frozenset[int]


CASES = (
    EvaluationCase(
        name="food delivery partnerships",
        post_text=(
            "A food delivery marketplace is expanding its delivery network and inviting "
            "restaurants to list menus and share meal promotions."
        ),
        profiles=(
            "An industrial packaging manufacturer specializing in shipping boxes and "
            "warehouse equipment.",
            "An independent restaurant group seeking food delivery marketplace integrations "
            "and local meal-promotion partners.",
            "A fintech company building invoice reconciliation and payment APIs for "
            "enterprise treasury teams.",
        ),
        relevant_profile_indexes=frozenset({1}),
    ),
    EvaluationCase(
        name="merchant payment integration",
        post_text=(
            "A digital payments provider invites regional retailers to integrate QR checkout "
            "and same-day settlements."
        ),
        profiles=(
            "An auto-parts supplier producing brake systems and battery components for "
            "electric vehicles.",
            "A restaurant delivery business connecting diners with local eateries.",
            "A retail payment processor offering QR acceptance and fast settlement tools "
            "to local shops.",
        ),
        relevant_profile_indexes=frozenset({2}),
    ),
    EvaluationCase(
        name="electric vehicle charging network",
        post_text=(
            "An electric vehicle charging network seeks charging-hardware suppliers and "
            "fleet operators for regional expansion."
        ),
        profiles=(
            "An EV charging hardware manufacturer supplying stations and working with "
            "commercial fleet operators.",
            "A digital banking group offering merchant credit and mobile banking services.",
            "A consumer brand selling meal kits and food delivery subscriptions.",
        ),
        relevant_profile_indexes=frozenset({0}),
    ),
    EvaluationCase(
        name="hospital scheduling pilot",
        post_text=(
            "A healthcare software vendor is looking for hospital partners to pilot "
            "clinical scheduling and patient administration tools."
        ),
        profiles=(
            "A restaurant group seeking a food delivery platform for online orders.",
            "An automotive manufacturer developing battery supply partnerships.",
            "A hospital network evaluating clinical scheduling systems and patient "
            "administration software.",
        ),
        relevant_profile_indexes=frozenset({2}),
    ),
    EvaluationCase(
        name="commercial solar installation",
        post_text=(
            "A renewable energy developer seeks solar installation contractors and "
            "commercial property partners."
        ),
        profiles=(
            "An insurance provider offering personal life and travel coverage.",
            "A solar installer providing rooftop systems for businesses and partnering "
            "with commercial real-estate owners.",
            "A payment startup building checkout tools for online retailers.",
        ),
        relevant_profile_indexes=frozenset({1}),
    ),
)

TOP_K = 2


def main() -> None:
    hits_at_1 = 0
    hits_at_k = 0
    total_relevant = 0

    for case in CASES:
        scores = rerank(case.post_text, list(case.profiles))
        ranked_indexes = sorted(range(len(scores)), key=lambda index: (-scores[index], index))
        hits = len(set(ranked_indexes[:TOP_K]) & case.relevant_profile_indexes)
        hits_at_1 += len(set(ranked_indexes[:1]) & case.relevant_profile_indexes)
        hits_at_k += hits
        total_relevant += len(case.relevant_profile_indexes)
        relevant_ranks = [
            rank
            for rank, profile_index in enumerate(ranked_indexes, start=1)
            if profile_index in case.relevant_profile_indexes
        ]
        print(
            f"{case.name}: first relevant rank = "
            f"{relevant_ranks[0] if relevant_ranks else 'not ranked'}"
        )

    precision_at_1 = hits_at_1 / len(CASES)
    precision_at_k = hits_at_k / (len(CASES) * TOP_K)
    recall_at_k = hits_at_k / total_relevant if total_relevant else 0.0
    print(f"precision@1: {precision_at_1:.3f}")
    print(f"precision@{TOP_K}: {precision_at_k:.3f}")
    print(f"recall@{TOP_K}: {recall_at_k:.3f}")
    print(f"cases: {len(CASES)} (curated smoke benchmark, not production accuracy)")


if __name__ == "__main__":
    main()
