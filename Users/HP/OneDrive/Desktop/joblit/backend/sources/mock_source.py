"""Synthetic job feed. Lets the whole pipeline run with no keys and no network,
and gives the ranking logic a deterministic fixture to be tested against."""
from __future__ import annotations

import random
from datetime import datetime, timedelta

from .base import Job, JobSource, SearchQuery

TEMPLATES = [
    ("Senior Backend Engineer", "Razorpay", "Bengaluru", "hybrid", 3500000, 5200000,
     "Own payment-critical services in Python and Go. You will design idempotent "
     "APIs on PostgreSQL and Kafka, run them on Kubernetes in AWS, and drive "
     "latency and reliability work. FastAPI, Redis, Terraform, gRPC."),
    ("Backend Engineer II", "Zerodha", "Bengaluru", "onsite", 2400000, 3600000,
     "Build trading-adjacent backend systems in Python and PostgreSQL. Redis "
     "caching, REST API design, high-throughput ingestion. Docker, Linux."),
    ("Staff Platform Engineer", "Freshworks", "Chennai", "hybrid", 5000000, 7500000,
     "Lead the platform group. Kubernetes, Terraform, AWS, Go, observability, "
     "CI/CD with GitHub Actions. System design and mentoring expected."),
    ("Python Backend Developer", "Zoho", "Chennai", "onsite", 1200000, 2000000,
     "Django and Flask services backed by MySQL. REST API development, Git, "
     "Agile delivery in a product team."),
    ("Senior Software Engineer, Data", "Swiggy", "Bengaluru", "hybrid", 3800000, 5500000,
     "Own batch and streaming pipelines: Spark, Airflow, Kafka, Snowflake, dbt. "
     "Python and SQL heavy. AWS infrastructure, Docker."),
    ("Full Stack Engineer", "Postman", "Remote - India", "remote", 3000000, 4600000,
     "React and TypeScript on the front, Node.js and PostgreSQL behind it. "
     "GraphQL, REST API, Docker, AWS. Product-minded engineers preferred."),
    ("Machine Learning Engineer", "Sarvam AI", "Bengaluru", "hybrid", 4000000, 6500000,
     "Train and serve LLM systems. PyTorch, Python, NLP, distributed training, "
     "Kubernetes, GPU scheduling. Research-to-production ownership."),
    ("Backend Engineer - Payments", "Stripe", "Remote - India", "remote", 4500000, 7000000,
     "Ruby and Go services at scale. API design, PostgreSQL, Kafka, "
     "idempotency and correctness under load. Strong system design bar."),
    ("Frontend Engineer", "CRED", "Bengaluru", "onsite", 2800000, 4200000,
     "React, TypeScript, Next.js. Design-system work with Figma handoff, "
     "performance budgets, animation-heavy surfaces."),
    ("DevOps Engineer", "Innovaccer", "Noida", "hybrid", 2200000, 3400000,
     "Terraform, Kubernetes, AWS, Jenkins, Ansible. CI/CD ownership, Linux "
     "administration, incident response."),
    ("Java Backend Engineer", "PhonePe", "Bengaluru", "onsite", 3000000, 4800000,
     "Spring Boot microservices, Kafka, MySQL, Redis. High-traffic UPI systems, "
     "JVM tuning, distributed transactions."),
    ("Data Analyst", "Meesho", "Bengaluru", "hybrid", 1500000, 2400000,
     "SQL and Python for category analytics. Tableau dashboards, experiment "
     "readouts, data analysis for growth teams."),
    ("Engineering Manager - Backend", "Groww", "Bengaluru", "hybrid", 6000000, 9000000,
     "Manage two backend squads. Java, Kotlin, Kafka, PostgreSQL. Hiring, "
     "roadmap ownership, system design review."),
    ("Site Reliability Engineer", "Dream11", "Mumbai", "onsite", 3200000, 5000000,
     "SRE for match-day scale. Kubernetes, Go, Python, Prometheus, Terraform, "
     "AWS. Capacity planning and chaos testing."),
    ("Product Manager - Platform", "Razorpay", "Bengaluru", "hybrid", 4000000, 6000000,
     "Own the developer platform roadmap. Works with API, docs and SDK teams. "
     "Product management background with technical depth required."),
    ("Golang Microservices Engineer", "Hasura", "Remote - India", "remote", 3200000, 5000000,
     "Go services, GraphQL engine internals, PostgreSQL, gRPC, Docker, "
     "Kubernetes. Open-source development culture."),
    ("Junior Software Engineer", "Infosys", "Pune", "onsite", 500000, 900000,
     "Graduate programme. Java, SQL, basic Linux. Training provided; service "
     "delivery projects across clients."),
    ("Cloud Architect", "Tata Consultancy Services", "Hyderabad", "hybrid", 3500000, 5500000,
     "Design AWS and Azure landing zones for enterprise clients. Terraform, "
     "Kubernetes, migration strategy, stakeholder consulting."),
]


class MockSource(JobSource):
    name = "mock"

    async def search(self, q: SearchQuery) -> list[Job]:
        rng = random.Random(hash(q.keywords) & 0xFFFF)
        out = []
        for i, (title, company, loc, mode, lo, hi, desc) in enumerate(TEMPLATES):
            posted = datetime.utcnow() - timedelta(days=rng.randint(0, 21))
            out.append(Job(
                source="mock",
                source_job_id=f"mock-{i}",
                url=f"https://example.com/jobs/mock-{i}",
                title=title, company=company, location=loc, work_mode=mode,
                description=f"{title} at {company}. {desc}",
                salary_min=lo, salary_max=hi, currency="INR",
                employment_type="fulltime",
                posted_at=posted.strftime("%Y-%m-%d"),
            ))
        return out
