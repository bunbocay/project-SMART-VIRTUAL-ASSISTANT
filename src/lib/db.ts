import { Pool, QueryResultRow } from "pg";

declare global {
  var __pgPool: Pool | undefined;
}

function getPool(): Pool | null {
  const connectionString = process.env.DATABASE_URL;
  if (!connectionString) {
    return null;
  }

  if (!global.__pgPool) {
    global.__pgPool = new Pool({
      connectionString,
      max: 10,
      idleTimeoutMillis: 30000,
      connectionTimeoutMillis: 3000,
    });
  }

  return global.__pgPool;
}

/**
 * Thực thi truy vấn PostgreSQL an toàn.
 * Trả về null nếu chưa cấu hình DATABASE_URL hoặc DB local chưa chạy,
 * giúp các API route tự động fallback sang dữ liệu mẫu để demo giao diện.
 */
export async function safeQuery<T extends QueryResultRow = QueryResultRow>(
  text: string,
  params: unknown[] = []
): Promise<T[] | null> {
  const pool = getPool();
  if (!pool) return null;

  try {
    const result = await pool.query<T>(text, params);
    return result.rows;
  } catch (error) {
    console.warn("[DB] Fallback to in-memory store:", (error as Error).message);
    return null;
  }
}
