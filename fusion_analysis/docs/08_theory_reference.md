# 8. Справочник методик, формул и номенклатуры

В этом разделе собраны математические модели, метрологические правила и единый
список литературы для всех расчётов **Fusion Analysis**. Пошаговые инструкции
по работе с интерфейсом находятся в разделах 1--6.

## Номенклатура ICTAC 2006 и классификация сегментов

Программа следует рекомендациям 2006 ICTAC [1] и принципу неизменяемости
первичных данных [2, 3]:

- строчная $t$ обозначает **время** (на графиках и в полях селекторов --- в
  минутах `мин`, внутри файлов и при расчёте физических площадей --- в секундах
  СИ `с`);
- прописная $T$ обозначает **температуру** (`°C`);
- для термогравиметрической кривой массы используется аббревиатура **ТГА** (а
  не `ТГ`, чтобы не путать с температурой стеклования $T_{\text{g}}$ [1]);
- сегмент с температурным размахом $\Delta T_{\text{span}} \le 2{,}0\,^\circ\text{C}$
  классифицируется как изотерма; неразрезанный цикл нагрева и охлаждения с
  $|T_{\text{end}} - T_{\text{start}}| \le 2{,}0\,^\circ\text{C}$ при большем
  размахе сохраняет полный маршрут `T₁ → T_max → T₂`.

## Фильтрация окном Ханна и конечные разности

Для сохранения длины ряда $N$ и исключения фазового сдвига вершин пиков
применяется симметричная свёртка окном Ханна полуширины
$h = \min(\lfloor w / 2 \rfloor, N - 1)$ с линейным касательным продолжением
краёв (метод наименьших квадратов по приграничному окну):

$$K_m = \frac{1}{2}\left(1 + \cos\frac{\pi m}{h + 1}\right), \qquad m \in [-h, h], \qquad \tilde{K}_m = \frac{K_m}{\sum_{j=-h}^{h} K_j}$$

В файле `.fusa` хранится совместимый коэффициент $k$, где $w = 10k$ при
$k \ge 2$. Первая и вторая производные рассчитываются без скрытого сглаживания
с регуляризацией $\Delta X_{\min} = \max\bigl(10^{-9}, \text{span}(X)/(500 N)\bigr)$:

$$\left(\frac{\mathrm{d}Y}{\mathrm{d}X}\right)_i = \begin{cases} \dfrac{Y_i - Y_{i-1}}{X_i - X_{i-1}}, & |X_i - X_{i-1}| \ge \Delta X_{\min}, \\ 0, & |X_i - X_{i-1}| < \Delta X_{\min}, \end{cases} \qquad \frac{\mathrm{d}^2 Y}{\mathrm{d}X^2} = \frac{\mathrm{d}}{\mathrm{d}X}\left(\frac{\mathrm{d}Y}{\mathrm{d}X}\right)$$

Применение производных: компьютерный анализ однотермопарных кривых (CA-CCA [2]),
разрешение ступеней ТГА через ДТГ [2, 4] и превращение ступени стеклования в
пик на кривой первой производной [3].

## Четыре модели базовой линии и интеграл пика

Из-за скачка теплоёмкости $\Delta C_p$ и изменения теплопередачи базовая линия
после пика смещается по уровню и наклону [3, 5]. Краевые наклоны крыльев $b_1$
и $b_2$ оцениваются линейной регрессией по локальному окну точек, задавая
касательные $y_{\text{pre}}(x) = y_1 + b_1(x - x_1)$ и
$y_{\text{post}}(x) = y_2 + b_2(x - x_2)$.

  | Модель            | Формула / принцип                                                                                                       | Назначение                                                    |
  | ---               | ---                                                                                                                     | ---                                                           |
  | **Линейная**      | $y_{\text{base}}(x) = y_1 + \frac{y_2 - y_1}{x_2 - x_1}(x - x_1)$                                                       | Симметричные пики при $\Delta C_p \approx 0$                  |
  | **Безье**         | $B(t) = (1 - t)^2 P_1 + 2(1 - t)t P_{\text{ctrl}} + t^2 P_2$, где $P_{\text{ctrl}}$ --- пересечение касательных крыльев | Плавно изгибающийся фон печи                                  |
  | **Сигмоидальная** | $y_{\text{base}}(x) = (1 - \alpha(x))\,y_{\text{pre}}(x) + \alpha(x)\,y_{\text{post}}(x)$ (ур. 71 в [3])                | Пики со смещением уровня ($\Delta C_p \ne 0$)                 |
  | **Ступенчатая**   | $y_{\text{pre}}(x)$ при $x \le x_{\text{step}}$ и $y_{\text{post}}(x)$ при $x > x_{\text{step}}$ (ур. 5a, рис. 8 в [5]) | Термодинамическое определение энтальпии перехода первого рода |

Площадь пика вычисляется методом трапеций с переводом минут в секунды СИ:

$$A_{\text{raw}} = \int_{t_1}^{t_2} \bigl(y(t) - y_{\text{base}}(t)\bigr)\,\mathrm{d}t$$

При указанной массе образца $m_{\text{S}} > 0$ (`SCRAM`, ур. 2 в [3]) интеграл
нормируется на массу (`мВ·с/мг` или `Дж/г`).

## Характеристические температуры пика и правило Зайферта

Согласно NIST SP 960-15 и обзору [6]:

- **`T_init`:** первое обнаружимое отклонение $|y - y_{\text{base}}| \ge 0{,}02 H_p$
  (истинный солидус $T_S$ при плавлении в интервале [6]).
- **`T_onset`:** экстраполированное касательное начало пика (температура
  инвариантных превращений [3, 6]). Реализуется тремя методами: локальной
  производной Савицкого--Голея [12, 13], линейной регрессией МНК на прямом
  фронте [6] и кусочно-линейной регрессией с оценкой 95 %-го доверительного
  интервала `±ΔX` [14, 15].
- **`T_peak` ($T_p$):** вершина пика (верхняя оценка ликвидуса, завышенная на
  тепловой перепад $\Delta T_{\text{lag}}$).
- **`T(tp - τ)`:** поправка ликвидуса по постоянной времени экспоненциального
  спада $\tau = (t_{20\%} - t_{80\%}) / \ln(0{,}8/0{,}2)$ на фактической кривой
  $T(t)$ без допущения равномерного нагрева.
- **`T_end` и `T_ret`:** экстраполированный конец пика и полный возврат на базу
  ($|y - y_{\text{base}}| \le 0{,}02 H_p$).

На кривых охлаждения учитывается убывание температуры $\mathrm{d}T < 0$ при
$\mathrm{d}t > 0$ [7]. Согласно правилу Зайферта [8], вблизи конгруэнтно
плавящихся соединений нельзя смешивать нескорректированное $T_p$ для
двухфазных составов и $T_{\text{onset}}$ для дистектики --- это создаёт ложный
волнообразный изгиб ликвидуса.

## Стеклование, степень превращения и профиль Фрейзера--Сузуки

По приведённому отклику (ур. 12.3 в [9], с учётом [6]):

$$C_p^{\text{red}}(T) = \frac{Y(T) - Y_g(T)}{Y_l(T) - Y_g(T)}$$

Условие $C_p^{\text{red}} = 0{,}5$ даёт среднюю температуру стеклования
$T_{g,\text{mid}}$, максимум $|\mathrm{d}Y/\mathrm{d}T|$ --- точку перегиба
$T_{\text{infl}}$, а метод равных площадей Мойнхана (ур. 12.7 в [9]) ---
фиктивную температуру $T_f$:

$$T_f = T^* - \int_{T_0}^{T^*} C_p^{\text{red}}(T)\,\mathrm{d}T$$

Доля превратившейся фазы $\alpha(t)$ и скорость $\mathrm{d}\alpha/\mathrm{d}t$
[7, 9]:

$$\alpha(t) = \frac{\int_{t_1}^{t} |y(\tau) - y_{\text{base}}(\tau)|\,\mathrm{d}\tau}{\int_{t_1}^{t_2} |y(\tau) - y_{\text{base}}(\tau)|\,\mathrm{d}\tau}, \qquad \frac{\mathrm{d}\alpha}{\mathrm{d}t} = \frac{|y(t) - y_{\text{base}}(t)|}{\int_{t_1}^{t_2} |y(\tau) - y_{\text{base}}(\tau)|\,\mathrm{d}\tau}$$

Асимметричный профиль Фрейзера--Сузуки (ур. 12.20 в [9]) с оценкой
асимметрии $a_3 = \ln(w_R / w_L)$ на полувысоте:

$$y(x) = a_0 \exp\!\left[-\frac{\ln 2}{a_3^2} \left\{\ln\!\left(1 + 2 a_3 \frac{x - a_1}{a_2}\right)\right\}^2\right]$$

## Синхронный анализ ТГА--ДТА и уравнение Ван Хумбека

Нормализация абсолютного изменения массы $\Delta m(t)$ (`мг`) в относительную
шкалу (`%`) по начальной навеске $m_0$ (`мг`) [4]:

$$\text{Mass}(t) = 100\% \cdot \frac{m_0 + \Delta m(t)}{m_0}, \qquad \Delta m = m_0 \cdot \frac{\Delta Y}{100}$$

При сопутствующем изменении массы под пиком ДТА/ДСК $|\Delta m_{\text{sync}}| > 0{,}0001\text{ мг}$
по уравнению (1) Ван Хумбека [10] (с учётом [7, 8]) рассчитывается удельный
эффект на единицу прореагировавшей или испарившейся массы:

$$\Delta H_{\text{react/vap}} = \frac{\int_{t_1}^{t_2} \bigl(y_{\text{DTA/DSC}}(t) - y_{\text{base}}(t)\bigr)\,\mathrm{d}t}{|\Delta m_{\text{sync}}|}$$

## Синхронизация видео ВТА с переменной частотой кадров (VFR)

Из-за роста теплового излучения по закону Стефана--Больцмана ($\propto T^4$)
камера динамически меняет экспозицию и пишет видео с переменной частотой
кадров [10, 11]. Чтобы исключить дрейф, из видеопотока считываются фактические
метки представления кадров $t_{\text{pts}}(k)$:

$$t_{\text{vid}}(k) = t_{\text{pts}}(k) - t_{\text{pts}}(0)$$

Телеметрия $E(t)$, $T(t)$ и $\mathrm{d}T/\mathrm{d}t$ линейно интерполируется
строго на сетку $t_{\text{vid}}(k)$ внутри общей временной области, а при
экспорте `.mp4` каждый кадр сохраняет свою точную метку времени через
кусочно-линейную коррекцию PTS.

## Литература

1. *Rouquerol J., Wadsö I., Lever T. J., Haines P. J.* Developments in
   Nomenclature // Handbook of Thermal Analysis and Calorimetry. Vol. 5. ---
   Amsterdam: Elsevier, 2008. --- Ch. 2. --- P. 13--54.
2. *Burlett D. J.* Quality Control // Handbook of Thermal Analysis and
   Calorimetry. Vol. 5. --- Amsterdam: Elsevier, 2008. --- Ch. 19. ---
   P. 697, 706, 724--728.
3. *Haines P. J., Reading M., Wilburn F. W.* Differential Thermal Analysis and
   Differential Scanning Calorimetry // Handbook of Thermal Analysis and
   Calorimetry. Vol. 1. --- Amsterdam: Elsevier, 1998. --- Ch. 5. ---
   P. 279--361.
4. *Gallagher P. K.* Thermogravimetry and Thermomagnetometry // Handbook of
   Thermal Analysis and Calorimetry. Vol. 1. --- Amsterdam: Elsevier, 1998. ---
   Ch. 4. --- P. 225--278.
5. *Richardson M. J., Charsley E. L.* Calibration and Standardisation in DSC //
   Handbook of Thermal Analysis and Calorimetry. Vol. 1. --- Amsterdam:
   Elsevier, 1998. --- Ch. 13. --- P. 547--575.
6. *Hildal K., Perepezko J. H.* Metals and Alloys // Handbook of Thermal
   Analysis and Calorimetry. Vol. 6. --- Amsterdam: Elsevier, 2018. ---
   Ch. 19. --- P. 781--803.
7. *Mikhail S. A., Webster A. H.* Thermal Analysis in Metallurgy // Handbook of
   Thermal Analysis and Calorimetry. Vol. 2. --- Amsterdam: Elsevier, 2003. ---
   Ch. 13. --- P. 657--775.
8. *Seifert H.-J.* General Inorganic Chemicals and Coordination Compounds //
   Handbook of Thermal Analysis and Calorimetry. Vol. 2. --- Amsterdam:
   Elsevier, 2003. --- Ch. 10. --- P. 418--440.
9. *Svoboda R., Málek J.* Thermal Behavior of Chalcogenide Glasses // Handbook
   of Thermal Analysis and Calorimetry. Vol. 6. --- Amsterdam: Elsevier, 2018. ---
   Ch. 12. --- P. 487--517.
10. *Van Humbeeck J.* Simultaneous Thermal Analysis // Handbook of Thermal
    Analysis and Calorimetry. Vol. 1. --- Amsterdam: Elsevier, 1998. ---
    Ch. 11. --- P. 497--508.
11. *Wiedemann H. G., Felder-Casagrande S.* Thermomicroscopy // Handbook of
    Thermal Analysis and Calorimetry. Vol. 1. --- Amsterdam: Elsevier, 1998. ---
    Ch. 10. --- P. 473--497.
12. *Press W. H., Teukolsky S. A.* Savitzky-Golay Smoothing Filters // Computers
    in Physics. --- 1990. --- Vol. 4, No. 6. --- P. 669--672.
13. *van Breugel F., Kutz J. N., Brunton B. W.* Numerical Differentiation of
    Noisy Data: A Unifying Multi-Objective Optimization Framework // IEEE
    Access. --- 2020. --- Vol. 8. --- P. 196865--196877.
14. *Pilgrim C.* piecewise-regression (aka segmented regression) in Python //
    Journal of Open Source Software. --- 2021. --- Vol. 6, No. 68. --- P. 3859.
15. *Muggeo V. M. R.* Interval estimation for the breakpoint in segmented
    regression: a smoothed score-based approach // Australian & New Zealand
    Journal of Statistics. --- 2017. --- Vol. 59, No. 3. --- P. 311--322.
