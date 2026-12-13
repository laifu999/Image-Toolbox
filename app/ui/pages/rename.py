from app.core.rename import RenameRules
from app.widgets.common import label
from app.widgets.parameters import Parameters, spin


SORTS = ("手動順序", "檔名", "拍攝日期", "修改日期", "檔案大小")


class RenameParameters(Parameters):
    def __init__(self, defaults):
        super().__init__()
        self.section("命名規則")
        self.text("template", "完整檔名（不含副檔名）", placeholder="{name}_{number}")
        self.form.addWidget(label("可用 {name}、{date}、{number}。原副檔名會保留。", "muted", True))
        self.text("prefix", "前綴")
        self.text("suffix", "後綴")
        self.text("find", "尋找文字")
        self.text("replace", "取代為")
        self.text("remove", "移除指定文字")
        self.check("date_prefix", "加入 EXIF 拍攝日期及時間")
        self.choice("extension_case", "副檔名大小寫", ("沿用原樣", "統一小寫", "統一大寫"))
        self.section("流水編號")
        self.sequence = self.check("sequence", "加上流水編號")
        self.numbering = self.pair((("start", "起始編號", spin(1, 0, 9999999)),
                                    ("digits", "編號位數", spin(3, 1, 12))))
        self.step = self.number("step", "遞增值", 1, 1, 9999999)
        self.section("順序與輸出")
        self.order = self.choice("order", "排序依據", SORTS)
        self.descending = self.check("descending", "由大到小／由新到舊")
        self.mode = self.choice("rename_mode", "操作方式", ("複製後重新命名", "直接重新命名"))
        self.finish()

    def update_controls(self):
        self.numbering.setVisible(self.sequence.isChecked() or "{number}" in self.fields["template"].text())
        self.show_fields(self.numbering.isVisibleTo(self), self.step)
        self.show_fields(self.order.currentIndex() != 0, self.descending)

    def rules(self):
        values = self.values()
        return RenameRules(values["prefix"], values["suffix"], values["template"], values["find"], values["replace"],
                           values["remove"], values["date_prefix"], values["sequence"], values["start"],
                           values["step"], values["digits"], ("keep", "lower", "upper")[self.fields["extension_case"].currentIndex()])
