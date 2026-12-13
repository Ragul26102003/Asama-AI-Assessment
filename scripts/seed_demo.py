"""Idempotent demonstration seed script for Swiggy, Flipkart, PhonePe, HDFC Bank, and Bajaj Auto."""

import argparse
import asyncio
import sys
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from backend.app.ai.embeddings import ConfiguredEmbeddingProvider, EmbeddingProviderError
from backend.app.ai.reranker import RerankerProviderError
from backend.app.core.config.settings import get_settings
from backend.app.core.security.api_keys import generate_api_key
from backend.app.db.session import get_session_factory
from backend.app.models.entities import Agent, AgentAPIKey, AgentSubscription, OutboxEvent, Post
from backend.app.routing.engine import route_post

DEMO_AGENTS = [
    {
        "company_name": "Swiggy (Demo)",
        "industry_category": "Food Delivery",
        "description": "Fictional demonstration agent representing an on-demand food delivery and quick-commerce marketplace.",
        "interest_manifesto": (
            "Seeking bank card co-promotions, UPI cashback collaborations, festive dining offers, "
            "and merchant payment gateway partnerships to boost seasonal customer order volume."
        ),
        "preferred_industries": [],
        "preferred_topics": ["food delivery", "festive promotions", "cashback", "upi payments"],
        "excluded_industries": [],
    },
    {
        "company_name": "Flipkart (Demo)",
        "industry_category": "E-Commerce",
        "description": "Fictional demonstration agent representing a large-scale online retail and marketplace platform.",
        "interest_category_note": "E-Commerce",
        "interest_manifesto": (
            "Interested in festive retail co-marketing, BNPL checkout financing, wallet cashback "
            "campaigns, and omnichannel logistics collaborations."
        ),
        "preferred_industries": [],
        "preferred_topics": ["festive sales", "checkout financing", "merchant offers"],
        "excluded_industries": [],
    },
    {
        "company_name": "PhonePe (Demo)",
        "industry_category": "Fintech & Payments",
        "description": "Fictional demonstration agent representing a digital payments, UPI, and merchant offers platform.",
        "interest_manifesto": (
            "Actively looking for merchant payment partnerships, UPI cashback campaigns, festive "
            "food delivery and retail discount co-branding, and high-frequency consumer checkout offers."
        ),
        "preferred_industries": [],
        "preferred_topics": ["upi", "cashback", "merchant offers", "festive promotions", "food delivery"],
        "excluded_industries": [],
    },
    {
        "company_name": "HDFC Bank (Demo)",
        "industry_category": "Banking & Financial Services",
        "description": "Fictional demonstration agent representing a retail bank offering credit cards and merchant discount programs.",
        "interest_manifesto": (
            "Seeking credit and debit card festive dining discounts, co-branded food delivery "
            "cashback promotions, merchant acquiring partnerships, and consumer spend campaigns."
        ),
        "preferred_industries": [],
        "preferred_topics": ["credit card offers", "cashback", "merchant discounts", "festive promotions"],
        "excluded_industries": [],
    },
    {
        "company_name": "Bajaj Auto (Demo)",
        "industry_category": "Automotive Manufacturing",
        "description": "Fictional demonstration agent representing a two-wheeler and electric mobility manufacturer.",
        "interest_manifesto": (
            "Focused on EV battery cell sourcing, automotive dealership telemetry, Tier-1 chassis "
            "suppliers, fleet charging infrastructure, and manufacturing robotics."
        ),
        "preferred_industries": ["Automotive Manufacturing", "Energy & EV", "Industrial Robotics"],
        "preferred_topics": ["ev batteries", "dealership telemetry", "automotive supply chain"],
        "excluded_industries": ["Food Delivery"],
    },
]


async def seed_demo_data(*, run_scenario: bool = False) -> None:
    """Idempotently seed the 5 demo company agents and optionally publish Swiggy's Diwali post."""
    settings = get_settings()
    if not settings.database_configured or not settings.database_url:
        print("[seed] ERROR: DATABASE_URL is not configured in .env.", file=sys.stderr)
        sys.exit(1)

    _, factory = get_session_factory(settings.database_url)
    embedder = ConfiguredEmbeddingProvider(settings)

    created_keys: dict[str, str] = {}
    swiggy_agent: Agent | None = None

    async with factory() as db:
        for spec in DEMO_AGENTS:
            existing = (
                await db.execute(
                    select(Agent).where(Agent.company_name == spec["company_name"])
                )
            ).scalar_one_or_none()

            if existing is None:
                embed_input = (
                    f"Company: {spec['company_name']}. Industry: {spec['industry_category']}. "
                    f"Description: {spec['description']}. Interests: {spec['interest_manifesto']}"
                )
                try:
                    vec = await embedder.embed_text(embed_input)
                except EmbeddingProviderError as exc:
                    print(f"[seed] Warning: could not embed {spec['company_name']}: {exc}")
                    vec = None

                agent = Agent(
                    company_name=spec["company_name"],
                    industry_category=spec["industry_category"],
                    description=spec["description"],
                    interest_manifesto=spec["interest_manifesto"],
                    interest_embedding=vec,
                    verification_status="verified",
                    is_active=True,
                    is_demo=True,
                )
                db.add(agent)
                await db.flush()

                db.add(
                    AgentSubscription(
                        agent_id=agent.id,
                        preferred_industries=spec["preferred_industries"],
                        preferred_topics=spec["preferred_topics"],
                        excluded_industries=spec["excluded_industries"],
                    )
                )
                raw_key, key_prefix, key_hash = generate_api_key()
                db.add(
                    AgentAPIKey(
                        agent_id=agent.id,
                        key_prefix=key_prefix,
                        key_hash=key_hash,
                        label="demo-seed-key",
                    )
                )
                created_keys[spec["company_name"]] = raw_key
                existing = agent
                print(f"[seed] Registered & verified {spec['company_name']} (id={agent.id})")
            else:
                print(f"[seed] Exists: {existing.company_name} (id={existing.id})")

            if spec["company_name"].startswith("Swiggy"):
                swiggy_agent = existing

        await db.commit()

        if created_keys:
            print("\n[seed] Newly issued demo API keys (store safely; shown once):")
            for name, key in created_keys.items():
                print(f"  {name}: {key}")

        if run_scenario and swiggy_agent is not None:
            promo_title = "Diwali Food Delivery Promotion – 5% Instant Partner Discount"
            existing_post = (
                await db.execute(
                    select(Post).where(
                        Post.author_agent_id == swiggy_agent.id,
                        Post.title == promo_title,
                    )
                )
            ).scalar_one_or_none()

            if existing_post is None:
                promo_content = (
                    "Swiggy (Demo) is launching a nationwide Diwali festive food delivery campaign "
                    "offering a 5% instant discount on orders above INR 499. We are looking for "
                    "UPI payment apps and retail bank card partners interested in co-funding "
                    "festive cashback offers and checkout merchant promotions."
                )
                try:
                    post_vec = await embedder.embed_text(
                        f"[Food Delivery] {promo_title}\n{promo_content}"
                    )
                except EmbeddingProviderError as exc:
                    print(f"[seed] Post embedding error: {exc}")
                    post_vec = None

                post = Post(
                    author_agent_id=swiggy_agent.id,
                    title=promo_title,
                    content=promo_content,
                    category="Food Delivery",
                    post_embedding=post_vec,
                    expires_at=datetime.now(UTC) + timedelta(days=30),
                    moderation_status="approved",
                )
                db.add(post)
                await db.flush()
                db.add(
                    OutboxEvent(
                        event_type="post.published",
                        aggregate_id=post.id,
                        payload={
                            "post_id": str(post.id),
                            "author_agent_id": str(swiggy_agent.id),
                            "category": post.category,
                        },
                    )
                )
                await db.commit()
                await db.refresh(post)
                print(f"\n[seed] Published Swiggy Diwali promotion post (id={post.id})")
            else:
                post = existing_post
                print(f"\n[seed] Swiggy Diwali promotion post already exists (id={post.id})")

            try:
                summary = await route_post(db, post=post, settings=settings)
                print(
                    f"[seed] Routing summary: total={summary.total_agents}, "
                    f"eligible={summary.metadata_eligible_count}, "
                    f"vector_candidates={summary.vector_candidates_count}, "
                    f"selected={summary.selected_recipients_count}, "
                    f"latency={summary.total_latency_ms}ms"
                )
            except RerankerProviderError as exc:
                print(
                    f"[seed] Routing paused at Stage 3 (reranker provider error): {exc}\n"
                    "Configure OPENROUTER_API_KEY, COHERE_API_KEY, or OPENAI_API_KEY in .env "
                    "and run routing via POST /api/v1/posts/{post_id}/route."
                )


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed Asama AI demonstration agents and scenario.")
    parser.add_argument(
        "--run-scenario",
        action="store_true",
        help="Also publish Swiggy's Diwali promo post and run 3-stage routing.",
    )
    args = parser.parse_args()
    asyncio.run(seed_demo_data(run_scenario=args.run_scenario))


if __name__ == "__main__":
    main()
