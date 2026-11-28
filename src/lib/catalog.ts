export type SizeType = "clothing" | "shoes" | "bedding" | "none";

export interface SubCategoryDef {
  id: string;
  name: string;
  sizeType: SizeType;
  hasColor: boolean;
  items: string[];
}

export const COLOR_OPTIONS: string[] = [
  "Đen",
  "Trắng",
  "Xám / Ghi",
  "Xanh navy",
  "Xanh dương",
  "Xanh lá",
  "Đỏ",
  "Hồng",
  "Vàng",
  "Cam",
  "Nâu",
  "Be / Kem",
  "Tím",
  "Nhiều màu / Họa tiết",
];

export interface MainCategoryDef {
  id: number;
  name: string;
  description: string;
  subCategories: SubCategoryDef[];
}

export const SIZE_OPTIONS: Record<Exclude<SizeType, "none">, string[]> = {
  clothing: [
    "Trẻ em (2 - 5 tuổi)",
    "Trẻ em (6 - 10 tuổi)",
    "Trẻ em (11 - 14 tuổi)",
    "XS",
    "S",
    "M",
    "L",
    "XL",
    "XXL",
    "Free Size",
  ],
  shoes: [
    "24",
    "26",
    "28",
    "30",
    "32",
    "34",
    "35",
    "36",
    "37",
    "38",
    "39",
    "40",
    "41",
    "42",
    "43",
    "44",
  ],
  bedding: [
    "1m2 x 1m8 (Đơn)",
    "1m6 x 2m",
    "1m8 x 2m",
    "2m x 2m2",
    "Tiêu chuẩn",
  ],
};

export const DONATION_CATALOG: MainCategoryDef[] = [
  {
    id: 1,
    name: "Quần áo",
    description: "Áo, quần, váy, đồng phục và phụ kiện giữ ấm",
    subCategories: [
      {
        id: "ao",
        name: "Áo",
        sizeType: "clothing",
        hasColor: true,
        items: [
          "Áo thun cộc tay",
          "Áo thun dài tay",
          "Áo sơ mi nam",
          "Áo sơ mi nữ",
          "Áo sơ mi đồng phục học sinh",
          "Áo khoác mỏng",
          "Áo gió",
          "Áo len",
          "Áo nỉ có mũ",
          "Áo ấm dày",
          "Áo phao",
          "Áo lông vũ",
          "Áo mưa",
        ],
      },
      {
        id: "quan",
        name: "Quần",
        sizeType: "clothing",
        hasColor: true,
        items: [
          "Quần dài vải",
          "Quần kaki",
          "Quần jean",
          "Quần thể thao",
          "Quần dài nỉ",
          "Quần short",
          "Quần đùi mặc nhà",
          "Quần legging",
          "Quần giữ nhiệt",
        ],
      },
      {
        id: "vay_phu_kien",
        name: "Váy, đồng phục và phụ kiện giữ ấm",
        sizeType: "clothing",
        hasColor: true,
        items: [
          "Váy, đầm",
          "Đồng phục học sinh",
          "Tất (vớ) mới",
          "Mũ len",
          "Găng tay",
          "Khăn quàng cổ",
        ],
      },
    ],
  },
  {
    id: 2,
    name: "Balo và dụng cụ học tập",
    description: "Balo, sách vở, dụng cụ và thiết bị học tập",
    subCategories: [
      {
        id: "balo_tui",
        name: "Balo và túi",
        sizeType: "none",
        hasColor: true,
        items: [
          "Balo học sinh tiểu học",
          "Balo học sinh THCS",
          "Balo học sinh THPT",
          "Cặp sách",
          "Túi vải đeo chéo",
          "Hộp bút",
          "Túi đựng bút",
        ],
      },
      {
        id: "dung_cu_hoc_tap",
        name: "Dụng cụ học tập",
        sizeType: "none",
        hasColor: false,
        items: [
          "Vở viết (ô ly)",
          "Sổ tay",
          "Bút bi",
          "Bút chì",
          "Bút mực",
          "Bút dạ",
          "Bút màu",
          "Sáp màu",
          "Thước kẻ",
          "Compa",
          "Eke",
          "Tẩy",
          "Gọt bút chì",
          "Kéo",
          "Hồ dán",
          "Máy tính cầm tay",
        ],
      },
      {
        id: "sach_tai_lieu",
        name: "Sách và tài liệu",
        sizeType: "none",
        hasColor: false,
        items: [
          "Sách giáo khoa",
          "Sách tham khảo còn tốt",
          "Truyện tranh",
          "Truyện thiếu nhi",
          "Sách kỹ năng",
          "Từ điển",
          "Bản đồ",
          "Bảng chữ cái",
        ],
      },
      {
        id: "thiet_bi_hoc_tap",
        name: "Thiết bị học tập",
        sizeType: "none",
        hasColor: false,
        items: [
          "Đèn bàn học",
          "Bàn học gấp",
          "Máy tính bảng cũ còn dùng được",
          "Laptop cũ còn dùng được",
        ],
      },
    ],
  },
  {
    id: 3,
    name: "Giày dép",
    description: "Giày thể thao, dép các loại, ủng và giày bảo hộ",
    subCategories: [
      {
        id: "giay",
        name: "Giày",
        sizeType: "shoes",
        hasColor: true,
        items: [
          "Giày thể thao",
          "Giày vải",
          "Giày bata",
          "Giày búp bê cho bé gái",
          "Giày bảo hộ",
        ],
      },
      {
        id: "dep",
        name: "Dép",
        sizeType: "shoes",
        hasColor: true,
        items: [
          "Dép quai hậu",
          "Dép xỏ ngón",
          "Dép lê",
          "Dép tổ ong",
          "Dép nhựa",
        ],
      },
      {
        id: "ung_di_mua",
        name: "Ủng & Giày đi mưa",
        sizeType: "shoes",
        hasColor: true,
        items: ["Ủng", "Giày đi mưa", "Ủng cao su"],
      },
    ],
  },
  {
    id: 4,
    name: "Chăn màn và đồ gia dụng",
    description: "Chăn bông, màn chống muỗi, nồi cơm và đồ dùng sinh hoạt",
    subCategories: [
      {
        id: "chan_man",
        name: "Chăn màn",
        sizeType: "bedding",
        hasColor: true,
        items: [
          "Chăn bông",
          "Chăn len",
          "Chăn nỉ",
          "Chăn mỏng",
          "Gối",
          "Ga trải giường",
          "Vỏ gối",
          "Mền cứu trợ",
          "Chăn giữ nhiệt",
          "Màn chống muỗi (mùng)",
          "Nệm",
          "Chiếu",
          "Thảm trải sàn",
          "Túi ngủ",
          "Áo choàng giữ ấm",
        ],
      },
      {
        id: "do_gia_dung",
        name: "Đồ gia dụng",
        sizeType: "none",
        hasColor: false,
        items: [
          "Nồi cơm điện",
          "Nồi",
          "Chảo",
          "Ấm đun nước",
          "Bát",
          "Đĩa",
          "Thìa",
          "Đũa",
          "Cốc",
          "Phích nước",
          "Bếp ga mini",
          "Bếp từ",
          "Quạt điện",
          "Quạt tích điện",
          "Đèn pin",
          "Đèn sạc",
          "Thùng chứa nước",
          "Xô",
          "Chậu",
          "Bình nước lọc",
          "Dụng cụ lọc nước",
        ],
      },
    ],
  },
  {
    id: 5,
    name: "Nhu yếu phẩm đóng gói",
    description: "Lương thực khô, thực phẩm đóng hộp, vệ sinh cá nhân và y tế",
    subCategories: [
      {
        id: "luong_thuc_kho",
        name: "Lương thực khô",
        sizeType: "none",
        hasColor: false,
        items: [
          "Gạo",
          "Mì gói",
          "Mì ăn liền",
          "Bún khô",
          "Phở khô",
          "Miến",
          "Cháo ăn liền",
          "Bột ngũ cốc",
          "Dầu ăn",
          "Nước mắm",
          "Muối",
          "Đường",
          "Nước tương",
          "Mì chính",
        ],
      },
      {
        id: "thuc_pham_dong_hop",
        name: "Thực phẩm đóng hộp / đóng gói",
        sizeType: "none",
        hasColor: false,
        items: [
          "Cá hộp",
          "Thịt hộp",
          "Pate",
          "Sữa hộp",
          "Sữa bột",
          "Bánh quy",
          "Bánh mì khô",
          "Nước đóng chai",
          "Nước lọc",
        ],
      },
      {
        id: "ve_sinh_ca_nhan",
        name: "Vệ sinh cá nhân",
        sizeType: "none",
        hasColor: false,
        items: [
          "Xà phòng",
          "Dầu gội",
          "Kem đánh răng",
          "Bàn chải đánh răng",
          "Khăn mặt",
          "Khăn tắm",
          "Băng vệ sinh",
          "Tã (bỉm) trẻ em",
          "Tã (bỉm) người lớn",
          "Khẩu trang",
          "Nước sát khuẩn",
        ],
      },
      {
        id: "y_te_co_ban",
        name: "Y tế cơ bản",
        sizeType: "none",
        hasColor: false,
        items: [
          "Thuốc thông thường (hạ sốt, cảm cúm)",
          "Băng gạc",
          "Bông y tế",
          "Cồn sát trùng",
          "Oxy già",
          "Bộ sơ cứu nhỏ",
        ],
      },
    ],
  },
];

/** Chuẩn hóa tiếng Việt không dấu để gợi ý tìm kiếm chính xác và thân thiện */
export function normalizeVietnamese(text: string): string {
  return text
    .toLowerCase()
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/đ/g, "d")
    .trim();
}

export function findCatalogSelection(categoryId: number, subCategoryId: string, itemName: string) {
  const main = DONATION_CATALOG.find((c) => c.id === categoryId);
  const sub = main?.subCategories.find((s) => s.id === subCategoryId);
  const matchedItem = sub?.items.find((i) => i === itemName);
  return { main, sub, matchedItem };
}
