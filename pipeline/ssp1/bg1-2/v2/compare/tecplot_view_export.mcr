#!MC 1410
$!ReadDataSet '"D:/Mithun_Files/Hernandez_Fig1_network/v2_geometry/MyGeom_coarse.dat"'
  ReadDataOption = New
  ResetStyle = Yes
  InitialPlotType = Cartesian3D
$!PlotType = Cartesian3D
$!FieldLayers ShowMesh = No
$!FieldLayers ShowShade = Yes
$!FieldLayers ShowEdge = No
$!FrameLayout ShowBorder = No
$!FrameLayout BackgroundColor = Black
$!ThreeDAxis FrameAxis{Show = No}
$!ThreeDView DrawInPerspective = No
$!ThreeDView PSIAngle = 34
$!ThreeDView ThetaAngle = 52
$!ThreeDView AlphaAngle = 123
$!View Fit
$!ExportSetup ExportFormat = PNG
$!ExportSetup ImageWidth = 2400
$!ExportSetup ExportFName = "C:/Users/Bagchi-Lab-6/AppData/Local/Temp/claude/s/387872378072/scratchpad/tec/tp_model.png"
$!Export
  ExportRegion = CurrentFrame
$!Quit
