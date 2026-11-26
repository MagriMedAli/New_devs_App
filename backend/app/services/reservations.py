from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, Any, List

async def calculate_monthly_revenue(property_id: str, tenant_id: str, month: int, year: int, db_session=None) -> Decimal:
    """
    Calculates revenue for a specific month, using the property's local timezone.
    """
    from sqlalchemy import text

    # Month boundaries are computed in the property's timezone (e.g. Europe/Paris),
    # not UTC. A booking at 2024-02-29 23:30 UTC is 1 March 00:30 in Paris and
    # belongs to March for that client. Postgres does the conversion with AT TIME ZONE.
    query = text("""
        SELECT COALESCE(SUM(r.total_amount), 0) AS total
        FROM reservations r
        JOIN properties p ON p.id = r.property_id AND p.tenant_id = r.tenant_id
        WHERE r.property_id = :property_id
          AND r.tenant_id = :tenant_id
          AND r.check_in_date >= (make_timestamp(:year, :month, 1, 0, 0, 0) AT TIME ZONE p.timezone)
          AND r.check_in_date <  ((make_timestamp(:year, :month, 1, 0, 0, 0) + INTERVAL '1 month') AT TIME ZONE p.timezone)
    """)

    result = await db_session.execute(query, {
        "property_id": property_id,
        "tenant_id": tenant_id,
        "year": year,
        "month": month,
    })
    total = result.scalar() or Decimal('0')
    return Decimal(str(total)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)

async def calculate_total_revenue(property_id: str, tenant_id: str) -> Dict[str, Any]:
    """
    Aggregates revenue from database.
    """
    try:
        # Import database pool
        from app.core.database_pool import db_pool
        
        # Reuse the shared global pool instead of creating a new engine per request
        await db_pool.initialize()
        
        if db_pool.session_factory:
            async with db_pool.get_session() as session:
                # Use SQLAlchemy text for raw SQL
                from sqlalchemy import text
                
                query = text("""
                    SELECT 
                        property_id,
                        SUM(total_amount) as total_revenue,
                        COUNT(*) as reservation_count
                    FROM reservations 
                    WHERE property_id = :property_id AND tenant_id = :tenant_id
                    GROUP BY property_id
                """)
                
                result = await session.execute(query, {
                    "property_id": property_id, 
                    "tenant_id": tenant_id
                })
                row = result.fetchone()
                
                if row:
                    # Amounts are stored with 3 decimals; round to cents once,
                    # on the exact Decimal sum, so totals don't drift by a cent.
                    total_revenue = Decimal(str(row.total_revenue)).quantize(
                        Decimal('0.01'), rounding=ROUND_HALF_UP
                    )
                    return {
                        "property_id": property_id,
                        "tenant_id": tenant_id,
                        "total": str(total_revenue),
                        "currency": "USD", 
                        "count": row.reservation_count
                    }
                else:
                    # No reservations found for this property
                    return {
                        "property_id": property_id,
                        "tenant_id": tenant_id,
                        "total": "0.00",
                        "currency": "USD",
                        "count": 0
                    }
        else:
            raise Exception("Database pool not available")
            
    except Exception as e:
        # Never fall back to hard-coded figures: the old mock data was keyed only by
        # property_id, so any DB error showed made-up (and other tenants') revenue.
        print(f"Database error for {property_id} (tenant: {tenant_id}): {e}")
        raise
