; =====================================================================
; 合金月神 汉化补丁 —— 新增代码（ca65）。原理见 docs/HACK.md。
;   BOOT    : 复位时经 $5115 映射到 $A000 的引导段（PRG bank 64）
;   RAMCODE : 复位时拷进卡带 RAM($6000) 常驻的代码（任何 bank 状态下都可达）
;
; 卡带 RAM 布局
;   $6000-$6AFF  本文件的代码、变量、中文名字串
;   $6B20-$6F1F  NT0 影子（960 tile + 64 属性）   $6F20-$72DF  NT0 的 ExRAM 镜像
;   $7320-$771F  NT1 影子                         $7720-$7ADF  NT1 的 ExRAM 镜像
;   $7B00-$7FFF  原版放在 MMC5 ExRAM 的工作内存（整体搬来，见 build.py）
;
; 一句话原理
;   字库 bank=0 的屏幕区域在 NMI/分屏 IRQ 里切到 MMC5 扩展属性模式($5104=1)：每格的
;   CHR bank 与调色板取自 ExRAM。ExRAM[格] = 页号 | 调色板<<6；页号由「正上方那一格
;   的 tile 是不是页标记」决定——一个字 = 上格页标记 + 下格 tile，与原版
;   「上格浊点 + 下格假名」同构。
;
; 写这个文件要注意
;   * 代码在 RAM 里，大量使用自改写（改指令的操作数高字节来换页）。被改写的指令都有
;     普通标号；这些代码段里不要用 @局部标号（遇到普通标号就失效）。
;   * NMI 收尾与主线程的写屏钩子共用自改写状态，靠 ex_busy 互斥。
;   * IRQ 钩子替换的是原版的延时循环，周期数必须与原版相等。
; =====================================================================
.import __RAMCODE_LOAD__, __RAMCODE_RUN__, __RAMCODE_SIZE__

; NPAGES（字库页数）、MARK_LO（页标记起始 tile 码）、VBLK（虚拟字块的起始高字节）
; 由 build.py 用 -D 传入，定义在 tools/zh.py。
; 两张 nametable 各有一份影子（tile+属性，1024 字节）和一份「ExRAM 镜像」（960 字节）。
; 低字节都对齐到 $20，这样四个数组可以共用同一个 Y 变址；每份影子之前的 32 字节恒为 0
; （第 0 行取「上一格」时读到的就是它）。
SH0       = $6B20          ; NT0 影子      $6B20-$6F1F
EX0       = $6F20          ; NT0 ExRAM 镜像 $6F20-$72DF（其后到 $731F 留空）
SH1       = $7320          ; NT1 影子      $7320-$771F
EX1       = $7720          ; NT1 ExRAM 镜像 $7720-$7ADF
ATTR_PER_FRAME = 6         ; NMI 里每帧最多展开几个属性字节（每个约 450 周期）
RING      = $0300          ; 原版 VRAM 写队列（环形，$A7 写指针 / $A8 读指针）

.segment "BOOT"
; 入口：bank63 $E9BB 改成 LDA #$C0 / STA $5115 / JMP $A000，此时 A=$C0
boot:
    sta $4017               ; 被顶掉的原指令
    lda #$02
    sta $5102               ; 打开卡带 RAM 写入（MMC5：$5102=2 且 $5103=1）
    lda #$01
    sta $5103
    lda #$00                ; 清零 $6000-$7FFF
    sta $10
    lda #$60
    sta $11
    ldy #$00
    tya
@clr:
    sta ($10),y
    iny
    bne @clr
    inc $11
    ldx $11
    cpx #$80
    bne @clr
@clx:                       ; 清零 ExRAM（此时 $5104=2，可写）
    sta $5C00,y
    sta $5D00,y
    sta $5E00,y
    sta $5F00,y
    iny
    bne @clx
    lda #<__RAMCODE_LOAD__  ; 拷贝 RAMCODE
    sta $10
    lda #>__RAMCODE_LOAD__
    sta $11
    lda #<__RAMCODE_RUN__
    sta $12
    lda #>__RAMCODE_RUN__
    sta $13
    ldx #>(__RAMCODE_SIZE__ + 255)
@cp:
    lda ($10),y
    sta ($12),y
    iny
    bne @cp
    inc $11
    inc $13
    dex
    bne @cp
    lda #$00
    sta $10
    sta $11
    sta $12
    sta $13
    jmp boot_exit

.segment "RAMCODE"
; ---------------------------------------------------------------------
boot_exit:                  ; 把 $A000 还给原版并回到原复位流程
    lda #$80
    sta $5115
    jmp $EC12

; ------------------------------ NMI ----------------------------------
nmi_entry:                  ; 替换 $E9C3 的保存寄存器
    sta $B3
    stx $B5
    sty $B4
    lda #$02
    sta $5104               ; vblank 内 ExRAM 可读写；CG 区域也按普通模式渲染
    lda #$00
    sta $5130               ; 之后原版写 $512x 的 bank 号高位须为 0
    jmp $E9C9

nmi_tail:                   ; 替换 $EBBB 起的 NMI 收尾
    inc $044C
    inc $B0
    lda ex_busy
    beq :+
    jmp nt_exit             ; 主线程正在用写屏钩子：这一帧什么都不碰
:   lda $A8
    sta ex_end
    ldx ex_tail
    jsr ex_drain
    stx ex_tail
    lda #ATTR_PER_FRAME
    jsr attr_flush
    ; ---- 帧顶区域显示哪张表、要不要扩展属性（判断照抄原版 $EB4A / $F912） ----
    lda #$FF
    sta nt_top              ; $FF=帧顶不用扩展属性；0/1=帧顶是该表的文字区
    lda $01
    and #$18
    beq nt_dec
    lda $044E
    cmp #$F0
    bcs nt_dec
    lda $044D
    and #$0F
    tay
    cpy #$06
    bcs nt_dec              ; 布局 6+：不处理
    ldx $EBC7,y
    lda $044E
    bmi :+
    and #$20
    beq :+
    ldx #$02
:   lda $0450,x
    bne nt_dec              ; 帧顶 bank 不是字库
    cpy #$00
    bne nt_t1
    bit $044D               ; 布局 0：帧顶是 NT0。带分屏（bit6）时它是 CG 位，不当文字区
    bvs nt_dec
    lda #$00
    beq nt_tset
nt_t1:
    lda #$01                ; 布局 1..5：帧顶是 NT1
nt_tset:
    sta nt_top
nt_dec:
    ; ---- ExRAM 归哪张表：帧顶是 NT0 文字区时归 NT0，否则归 NT1 ----
    lda nt_top
    beq :+
    lda #$01
:   cmp ex_act
    beq nt_rb
    sta ex_act              ; 换表：清掉待办属性，从影子逐行重建该表的 ExRAM
    lda #$00
    sta rb_row
    sta at_ndirty
    ldx #127
nt_clr:
    sta at_dirty,x
    dex
    bpl nt_clr
nt_rb:
    lda rb_row
    cmp #30
    bcs nt_modes
    jsr ex_rebuild
nt_modes:
    ldx #$02                ; 分屏区 1（NT1）
    ldy #$00
    lda $0451
    bne nt_m1
    lda ex_act
    cmp #$01
    bne nt_m1
    lda rb_row
    cmp #30
    bcc nt_m1
    ldx #$01
    ldy #$02
nt_m1:
    stx exmode+1
    sty exhi+1
    lda nt_top
    cmp ex_act
    bne nt_exit
    lda rb_row
    cmp #30
    bcc nt_exit
    lda #$01
    sta $5104
    lda #$02
    sta $5130
nt_exit:
    lda $B3
    ldx $B5
    ldy $B4
    rti

; 从影子重建当前表的 ExRAM（每次调用做 RB_ROWS 行，rb_row 记进度，30 = 完成）。
; 不占 ExRAM 的那张表平时只记影子（见 ex_run 的快路径），轮到它显示文字时才在这里补算。
RB_ROWS = 4
ex_rebuild:
    lda #RB_ROWS
    sta rb_n
rb_next:
    ldx rb_row
    cpx #30
        bcc rb_cont
    jmp rb_out
rb_cont:
    txa
    lsr
    lsr
    lsr
    sta rb_ih               ; 行首格序号高字节
    ldy ex_act
    lda shb,y
    clc
    adc rb_ih
    sta rb_up+2
    lda exb,y
    clc
    adc rb_ih
    sta rb_w+2
    lda rb_ih
    clc
    adc #$5C
    sta rb_e+2
    lda shb,y
    clc
    adc #$03
    sta rb_a+2
    txa
    lsr
    lsr
    asl
    asl
    asl
    sta rb_ai               ; 属性序号 = (行>>2)*8 + 列>>2
    txa
    and #$02
    sta rb_qy               ; 非 0：属性字节的下半（高 4 位）
    txa
    and #$07
    asl
    asl
    asl
    asl
    asl
    tay                     ; Y = 行首格序号低字节
    lda #$08
    sta rb_c
rb_col:
    ldx rb_ai
rb_a:   lda SH0+$3C0,x
    ldx rb_qy
    beq rb_q0
    lsr
    lsr
    lsr
    lsr
rb_q0:  sta rb_v
    ror
    ror
    ror
    and #$C0
    sta rb_p                ; 左两格
    jsr rb_cell
    jsr rb_cell
    lda rb_v
    asl
    asl
    asl
    asl
    and #$C0
    sta rb_p                ; 右两格
    jsr rb_cell
    jsr rb_cell
    inc rb_ai
    dec rb_c
    bne rb_col
    inc rb_row
    dec rb_n
        beq rb_loop
    jmp rb_next
rb_loop:
rb_out:
    rts
rb_cell:
rb_up:  lda SH0-32,y        ; 正上方一格
        cmp #MARK_LO
        bcc rb_base
        cmp #MARK_LO+NPAGES
        bcs rb_base
        sbc #MARK_LO-2
        bne rb_have
rb_base: lda #$00
rb_have:
        ora rb_p
rb_w:   sta EX0,y
rb_e:   sta $5C00,y
        iny
        rts

; ------------------------------ IRQ ----------------------------------
; 三个钩子都替换原版的纯延时循环，周期数与原版严格相等。
irq_d4:                     ; 原 $F986: LDY #4 / JSR $FFD7（33 周期，出口 Y=0）
    lda #$00                ; 2
    sta $5130               ; 4
    tay                     ; 2
    pha                     ; 3
    pla                     ; 4
    nop                     ; 2   -> 17 + JSR/RTS 12 + 钩子处 2 个 NOP 4 = 33
    rts
irq_d7:                     ; 原 $F999: LDY #7 / JSR $FFD7（48 周期，出口 Y=0，A 保留）
    pha                     ; 3
    lda #$00                ; 2
    sta $5130               ; 4
    tay                     ; 2
    pla                     ; 4
    pha                     ; 3
    pla                     ; 4
    pha                     ; 3
    pla                     ; 4
    bit $00                 ; 3   -> 32 + 12 + 4 = 48
    rts
irq_mode:                   ; 原 $FF8D: LDY #3 / JSR $FFD5 / LDY $0635（36 周期）
    lda exmode,y            ; 4   钩子处先 LDY $0635(4)
    sta $5104               ; 4
    lda exhi,y              ; 4
    sta $5130               ; 4   -> 16 + 12 + 4 + 4 = 36
    rts

; --------------------------- 写屏钩子 ---------------------------------
; W2：渲染关闭时主线程直接把队列记录刷进 PPU（原 $E6E5，两处调用）
w2_wrap:
    stx w2x
    jsr $E6E5
    stx ex_end
    inc ex_busy
    lda #$02
    sta $5104
    ldx w2x
    dex                     ; 指回记录头（方向字节）
    jsr ex_drain
    stx ex_tail
    lda #64
    jsr attr_flush
    ldx ex_tail
    dec ex_busy
    rts                     ; X = 记录末尾（原版随后 STX $A8）

; W3：按描述符直接写 PPU 的一行/一列（原 $E384-$E3A0）
w3_row:
    ldx $0626
    lda $062A
    and #$80
    beq @arr
    lda ($A9),y             ; 填充模式：同一个字节写 X 次
@f: sta $2007
    dex
    bne @f
    inc ex_busy             ; 先置忙：NMI 收尾见忙就不碰下面这些被改写的状态
    lda #$EA                ; NOP
    bne @ex
@arr:
    lda ($A9),y
    sta $2007
    iny
    dex
    bne @arr
    inc ex_busy
    lda #$E8                ; INX
@ex:
    sta srcinc
    sty w3y
    lda #$02
    sta $5104
    lda $A9
    sta src+1
    lda $AA
    sta src+2
    lda $0626
    sta ex_len
    lda $0629
    sta ex_hi
    lda $0628
    sta ex_lo
    lda $062A
    and #$01
    sta ex_dir
    ldx #$00
    jsr ex_run
    lda #$E8
    sta srcinc
    lda #<RING
    sta src+1
    lda #>RING
    sta src+2
    lda #64
    jsr attr_flush
    dec ex_busy
    ldy w3y
    jmp $E3A1

; 处理队列里 X..ex_end 的记录： [方向][长度][地址高][地址低][数据...]
ex_drain:
    cpx ex_end
    beq @done
    lda RING,x
    bmi @done               ; 命令记录（原版不会越过它推进 $A8）
    sta ex_dir
    inx
    lda RING,x
    sta ex_len
    inx
    lda RING,x
    sta ex_hi
    inx
    lda RING,x
    sta ex_lo
    inx
    jsr ex_run
    jmp ex_drain
@done:
    rts

; 一段连续写入：PPU 地址 ex_hi:ex_lo，ex_len 字节，ex_dir≠0 为竖向(+32)；
; 数据 = src 操作数,X（srcinc 为 NOP 时是填充）。出口 X 前进 ex_len。
ex_run:
    lda ex_len
        bne xr_ok1
    jmp xr_skip
xr_ok1:
    lda ex_hi
    cmp #$20
        bcs xr_ok2
    jmp xr_skip
xr_ok2:
    cmp #$30
        bcc xr_ok3
    jmp xr_skip
xr_ok3:
    ldy #$00
    and #$08                ; 原版约定：$28xx-$2Bxx = NT1，其余 = NT0
    bne xr_p1
    lda $0450               ; NT0 平时是 CG：只有场景 bank=0（密语/存档等系统画面）才值得记影子，
    beq xr_p0               ; 否则直接跳过——普通场景零额外开销
    jmp xr_skip
xr_p1:
    iny
xr_p0:
    sty ex_pg
    lda #$80
    sta ex_live             ; 走到慢路径的一定是占着 ExRAM 的那张表
    lda ex_hi
    and #$03
    sta ex_ih
    cpy ex_act
    beq xr_slow
    ; ---- 快路径：只把字节记进影子（tile 区与属性区同一个数组） ----
    clc
    lda shb,y
    adc ex_ih
    sta xf_s+2
    lda src+1
    sta xf_l+1
    lda src+2
    sta xf_l+2
    lda #$04
    sec
    sbc ex_ih
    sta xf_pg               ; 到该表影子末尾还剩几页
    ldy ex_lo
xf_loop:
xf_l:   lda RING,x
xf_s:   sta SH0,y
        lda srcinc
        cmp #$E8
        bne xf_ni
        inx
xf_ni:  dec ex_len
        beq xf_done
        lda ex_dir
        bne xf_v
        iny
        bne xf_loop
xf_bump: inc xf_s+2
        dec xf_pg
        bne xf_loop
        lda srcinc          ; 越过该表影子的 1KB（不该发生）：丢弃余下字节
        cmp #$E8
        bne xf_done
        txa
        clc
        adc ex_len
        tax
        rts
xf_v:   tya
        clc
        adc #$20
        tay
        bcc xf_loop
        bcs xf_bump
xf_done: rts
xr_slow:
    lda ex_ih
    cmp #$03
    bne xr_tiles
    lda ex_lo
    cmp #$C0
    bcc xr_tiles
    jmp ex_attr
xr_skip:
    lda srcinc
    cmp #$E8
    bne :+
    txa
    clc
    adc ex_len
    tax
:   rts
xr_tiles:
    ldy ex_pg
    clc
    lda shb,y
    adc ex_ih
    sta sh+2
    sta up+2
    lda exb,y
    adc ex_ih
    sta exr+2
    sta exw+2
    lda ex_ih
    adc #$5C
    sta ex+2
    ldy ex_lo
tloop:
src:    lda RING,x          ; 操作数/指令均会被改写
sh:     sta SH0,y
up:     lda SH0-32,y        ; 正上方一格
        cmp #MARK_LO
        bcc xr_base
        cmp #MARK_LO+NPAGES
        bcs xr_base
        sbc #MARK_LO-2      ; C=0：A-(MARK_LO-2)-1 = 页号 1..NPAGES
        bne xr_have
xr_base: lda #$00
xr_have:
        sta ex_t
exr:    lda EX0,y
        and #$C0            ; 保留调色板位
        ora ex_t
exw:    sta EX0,y
        bit ex_live
        bpl srcinc
ex:     sta $5C00,y
srcinc: inx
        dec ex_len
        beq xr_done
        lda ex_dir
        bne xr_v
        iny
        bne tloop
xr_bump: inc sh+2
        inc up+2
        inc exr+2
        inc exw+2
        inc ex+2
        bne tloop           ; 恒真
xr_v:   tya
        clc
        adc #$20
        tay
        bcc tloop
        bcs xr_bump
xr_done: rts

; 属性表写入：只更新影子并置脏，展开成逐格调色板的重活留给 attr_flush 分帧做
ex_attr:
    lda src+1
    sta asrc+1
    lda src+2
    sta asrc+2
    ldy ex_pg
    lda shb,y
    clc
    adc #$03
    sta xa_c+2
    sta xa_s+2
xa_loop:
asrc:   lda RING,x
        sta at_v
        lda srcinc
        cmp #$E8
        bne xa_noinc
        inx
xa_noinc:
        lda ex_lo
        sec
        sbc #$C0
        tay                 ; Y = 属性序号 0..63
        lda at_v
xa_c:   cmp SH0+$3C0,y
        beq xa_next         ; 没变
xa_s:   sta SH0+$3C0,y
        tya
        ldy ex_pg
        beq :+
        ora #$40            ; 脏表下标 = 表号*64 + 属性序号
:       tay
        lda at_dirty,y
        bne xa_next
        lda #$01
        sta at_dirty,y
        inc at_ndirty
xa_next:
        inc ex_lo
        beq xa_out          ; 越过 $2xFF
        dec ex_len
        bne xa_loop
xa_out: rts

; 展开至多 A 个脏属性字节
attr_flush:
    sta at_budget
    lda at_ndirty
    beq af_done
    ldy #127
af_loop:
    lda at_dirty,y
    beq af_next
    lda #$00
    sta at_dirty,y
    dec at_ndirty
    sty at_i
    jsr attr_apply
    ldy at_i
    dec at_budget
    beq af_done
    lda at_ndirty
    beq af_done
af_next:
    dey
    bpl af_loop
af_done:
    rts

; Y = 表号*64 + 属性序号：把该属性字节展开成 4x4 格的调色板位，写进镜像（和 ExRAM）
attr_apply:
    ldx #$00
    cpy #$40
    bcc :+
    inx
:   stx at_pg
    tya
    and #$3F
    tay                     ; Y = 属性序号
    lda shb,x
    clc
    adc #$03
    sta ap_ld+2
ap_ld:  lda SH0+$3C0,y
    sta at_v
    tya
    lsr
    lsr
    lsr
    lsr                     ; 属性行>>1 = 格序号的高字节
    sta at_p
    clc
    adc exb,x
    sta ap_r1+2
    sta ap_w1+2
    sta ap_r2+2
    sta ap_w2+2
    lda at_p
    clc
    adc #$5C
    sta ap_e1+2
    sta ap_e2+2
    lda #$00
    cpx ex_act
    bne :+
    lda #$80
:   sta at_live
    tya
    and #$08                ; 属性行奇偶 -> +128
    asl
    asl
    asl
    asl
    sta at_y
    tya
    and #$07
    asl
    asl
    ora at_y
    sta at_y                ; 4x4 块左上角格序号的低字节
    lda #$04
    sta at_r
    cpy #56                 ; 最后一行属性只管 2 行 tile
    bcc :+
    lda #$02
    sta at_r
:   lda at_v                ; 四个象限的调色板位（移到 bit7-6）
    ror
    ror
    ror
    and #$C0
    sta at_q                ; 左上 (bit1-0)
    lda at_v
    asl
    asl
    asl
    asl
    and #$C0
    sta at_q+1              ; 右上 (bit3-2)
    lda at_v
    asl
    asl
    and #$C0
    sta at_q+2              ; 左下 (bit5-4)
    lda at_v
    and #$C0
    sta at_q+3              ; 右下 (bit7-6)
    ldx #$00                ; X = 象限行偏移 0 / 2
ap_row:
    ldy at_y
    jsr ap_two
    inx
    jsr ap_two
    dex
    lda at_y
    clc
    adc #$20
    sta at_y
    dec at_r
    beq ap_done
    lda at_r
    and #$01                ; 每两行换到下半象限
    bne ap_row
    inx
    inx
    bne ap_row
ap_done:
    rts
ap_two:                     ; 同一象限的左右两格（EX0 低字节 $20：绝对,Y 自带进位）
    lda at_q,x
    sta at_p
ap_r1:  lda EX0,y
        and #$3F
        ora at_p
ap_w1:  sta EX0,y
        bit at_live
        bpl :+
ap_e1:  sta $5C00,y
:       iny
ap_r2:  lda EX0,y
        and #$3F
        ora at_p
ap_w2:  sta EX0,y
        bit at_live
        bpl :+
ap_e2:  sta $5C00,y
:       iny
        rts

shb:    .byte >SH0, >SH1    ; 影子基址高字节（按表号）
exb:    .byte >EX0, >EX1    ; 镜像基址高字节

; ============================ 文本层 ==================================
; 原版：PPU 串里的 $0E/$0F 是「标记」，锁存后写进字的上格（浊点/半浊点）。
; 汉化：再加 NPAGES 个页标记 $F0..；上格写页标记（第 0 页里这些 tile 是空白），
;       下格的 tile 就从对应字库页取。
is_mark:                    ; A 是不是标记？是 -> C=1（A 不变）
    cmp #$0E
    beq im_yes
    cmp #$0F
    beq im_yes
    cmp #MARK_LO
    bcc im_no
    cmp #MARK_LO+NPAGES
    bcs im_no
im_yes:
    sec
    rts
im_no:
    clc
    rts

; 对话打字机（bank62 $92F4）：原版把浊点记进两张位图（$05D7/$05E7，滚屏重绘用），
; 只能表示 2 种标记；改成每格 1 字节的标记数组 markarr[行*32+列]。
e1_mark:
    jsr is_mark
    bcc e1_out
    sta $27
    pha
    lda $33                 ; 行 0..3
    asl
    asl
    asl
    asl
    asl
    clc
    adc $14                 ; 列
    tay
    pla
    sta markarr,y
    sec
e1_out:
    rts

redraw_marks:               ; 重绘某行的上格（bank62 $93A4），$13=行，缓冲 $04A8 已填 $FE
    lda $13
    asl
    asl
    asl
    asl
    asl
    tax
    ldy #$00
rm_loop:
    lda markarr,x
    beq rm_next             ; 0 = 无标记
    sta $04A8,y
rm_next:
    inx
    iny
    cpy #$20
    bne rm_loop
    rts

scroll_marks:               ; 文本上滚一行（bank62 $943D）
    ldx #$00
sm_loop:
    lda markarr+32,x
    sta markarr,x
    inx
    cpx #96
    bne sm_loop
    lda #$00
sm_clr:
    sta markarr,x
    inx
    cpx #128
    bne sm_clr
    rts

clear_marks:                ; 清空文本框（bank62 $94A3）
    lda #$00
    ldx #127
cm_loop:
    sta markarr,x
    dex
    bpl cm_loop
    rts

; 块 -> PPU 串（替换 $EFB9 入口）。X/Y = 块号低/高，A = 0 写 $0469 缓冲，否则写 $0481。
;   块号 >= VBLK*256 为「虚拟字块」，不查表，直接合成：
;     高字节 = VBLK        -> [1][低字节]                第 0 页的 tile / 原样字节
;     高字节 = VBLK+p      -> [2][页标记 p][低字节]      第 p 页的字
;   块号 < $80 且在 name_idx 里有登记 -> 用 name_dat 里的中文名字串（特殊串格式）
blk_hook:
    cpy #VBLK
    bcs bh_virt
    cpy #$00
    bne bh_orig
    cpx #$80
    bcs bh_orig
    pha
    lda name_idx,x
    bne bh_name
    pla
bh_orig:
    stx $80
    sty $81
    pha
    jmp $EFBE
bh_virt:
    cmp #$00
    beq bh_v0
    lda #$18
bh_v0:
    sta bh_x
    txa
    ldx bh_x
    cpy #VBLK
    bne bh_page
    sta $046A,x
    lda #$01
    sta $0469,x
    rts
bh_page:
    sta $046B,x
    tya
    clc
    adc #MARK_LO-VBLK-1
    sta $046A,x
    lda #$02
    sta $0469,x
    rts
bh_name:                    ; A = 槽号+1，栈上是缓冲选择
    sec
    sbc #$01
    pha
    lsr
    lsr
    lsr                     ; 槽号>>3 -> 槽表地址的高字节增量（每槽 32 字节）
    clc
    adc #>name_dat
    sta bh_ld1+2
    sta bh_ld2+2
    pla
    and #$07
    asl
    asl
    asl
    asl
    asl
    tay
    pla
    beq bh_n0
    lda #$18
bh_n0:
    tax
bh_ld1:
    lda name_dat,y          ; 首字节 = 串长
    sta bh_x
    iny
bh_ncp:
bh_ld2:
    lda name_dat,y
    sta $0469,x
    iny
    inx
    dec bh_x
    bne bh_ncp
    rts


; ------------------------------ 变量 ----------------------------------
exmode:  .byte $02, $02, $02, $02      ; 各分屏区的 $5104 值
exhi:    .byte $00, $00, $00, $00      ; 各分屏区的 $5130 值
ex_tail: .byte 0                       ; 队列里已处理到的位置
ex_end:  .byte 0
ex_busy: .byte 0
ex_dir:  .byte 0
ex_len:  .byte 0
ex_hi:   .byte 0
ex_lo:   .byte 0
ex_ih:   .byte 0
w2x:     .byte 0
w3y:     .byte 0
at_v:    .byte 0
at_x:    .byte 0
at_y:    .byte 0
at_r:    .byte 0
at_p:    .byte 0
at_q:    .byte 0, 0, 0, 0
at_i:    .byte 0
at_budget: .byte 0
at_ndirty: .byte 0
at_dirty: .res 128, 0             ; 脏属性：下标 = 表号*64 + 属性序号
at_pg:    .byte 0
at_live:  .byte 0
ex_pg:    .byte 0
ex_live:  .byte 0
ex_t:     .byte 0
ex_act:   .byte 1                 ; ExRAM 当前归哪张表（0/1）
rb_row:   .byte 30                ; 重建进度：下一个要重建的行，30 = 就绪
rb_n:     .byte 0
rb_ih:    .byte 0
rb_ai:    .byte 0
rb_qy:    .byte 0
rb_c:     .byte 0
rb_v:     .byte 0
rb_p:     .byte 0
xf_pg:    .byte 0
nt_top:   .byte $FF
bh_x:     .byte 0
markarr:  .res 128, 0             ; 对话框 4 行 x 32 列的上格标记
name_idx: .res 128, 0             ; 块号 -> 名字槽号+1（build.py 填）
name_dat: .res 32*24, 0           ; 每槽 32 字节：[长度][特殊串缓冲内容]

.assert * <= SH0 - 32, error, "RAMCODE 越界：必须在影子区之前结束"
