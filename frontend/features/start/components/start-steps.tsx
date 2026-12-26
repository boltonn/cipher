import {
  Stepper,
  StepperIndicator,
  StepperItem,
  StepperNav,
  StepperSeparator,
  StepperTitle,
} from "@/components/ui/stepper";

const STEPS = ["Choose a folder", "Find files", "Choose analytics", "Process"] as const;

export type StartStep = 1 | 2 | 3 | 4;

/** Where you are in the guided start. */
export function StartSteps({ step }: { step: StartStep }) {
  return (
    <Stepper value={step}>
      <StepperNav>
        {STEPS.map((title, index) => (
          <StepperItem key={title} step={index + 1} completed={index + 1 < step}>
            <span className="flex items-center gap-2">
              <StepperIndicator />
              <StepperTitle className="hidden sm:inline">{title}</StepperTitle>
            </span>
            {index < STEPS.length - 1 && <StepperSeparator />}
          </StepperItem>
        ))}
      </StepperNav>
    </Stepper>
  );
}
