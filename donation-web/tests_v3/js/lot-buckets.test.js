// Chạy: node --experimental-default-type=module tests_v3/js/lot-buckets.test.js
import { test } from "node:test";
import assert from "node:assert/strict";
import { lotBuckets } from "../../static/v3/shared/lot-buckets.js";

const lot = (over) => ({
  approved_quantity: 8,
  withdrawn_quantity: 0,
  reserved_quantity: 0,
  delivered_quantity: 0,
  available_quantity: 8,
  ...over,
});

test("lô mới: toàn bộ khả dụng, không có phần khóa", () => {
  const b = lotBuckets(lot({}));
  assert.deepEqual([b.available, b.blocked, b.reserved, b.delivered, b.withdrawn], [8, 0, 0, 0, 0]);
  assert.equal(b.consistent, true);
});

test("rút kho trừ khỏi khả dụng và thành bucket riêng", () => {
  const b = lotBuckets(lot({ withdrawn_quantity: 3, available_quantity: 5 }));
  assert.deepEqual([b.available, b.withdrawn, b.blocked], [5, 3, 0]);
});

test("lô bị khóa: phần không khả dụng nằm trong blocked", () => {
  const b = lotBuckets(lot({ available_quantity: 0 }));
  assert.equal(b.blocked, 8);
  assert.equal(b.consistent, true);
});

test("giữ chỗ và đã giao tách khỏi khả dụng, tổng vẫn khớp approved", () => {
  const b = lotBuckets(lot({ reserved_quantity: 3, delivered_quantity: 1, available_quantity: 4 }));
  assert.deepEqual([b.reserved, b.delivered, b.available, b.blocked], [3, 1, 4, 0]);
  assert.equal(b.approved, b.available + b.blocked + b.reserved + b.delivered + b.withdrawn);
});

test("dữ liệu lệch (khả dụng vượt phần còn lại) bị đánh dấu không nhất quán", () => {
  const b = lotBuckets(lot({ available_quantity: 9 }));
  assert.equal(b.blocked, -1);
  assert.equal(b.consistent, false);
});

test("thiếu trường thì coi là 0 chứ không phải NaN", () => {
  const b = lotBuckets({ approved_quantity: 2, available_quantity: 2 });
  assert.deepEqual([b.withdrawn, b.reserved, b.delivered, b.blocked], [0, 0, 0, 0]);
});
